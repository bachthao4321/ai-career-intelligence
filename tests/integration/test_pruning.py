import asyncio
import os

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.db.models import Job
from app.ingestion.service import import_records, prune_missing
from app.main import create_app
from app.schemas.ingestion import JobRecord

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.getenv("RUN_INTEGRATION") != "1", reason="Set RUN_INTEGRATION=1"),
]


async def test_vanished_listings_are_deleted_unless_saved_and_return_when_relisted(
    isolated_database: tuple[AsyncEngine, str], settings: Settings, record: JobRecord
) -> None:
    engine, url = isolated_database
    config = settings.model_copy(update={"database_url": SecretStr(url), "app_env": "local"})

    def job(identity: str) -> JobRecord:
        return record.model_copy(
            update={
                "source": "employer_ats",
                "source_job_id": identity,
                "title": identity,
                "description": record.description + " " + identity,
            }
        )

    kept, gone, saved, other_board = (
        job("greenhouse:acme:1"),
        job("greenhouse:acme:2"),
        job("greenhouse:acme:3"),
        job("lever:beta:9"),
    )
    await import_records(engine, [kept, gone, saved, other_board], config)
    async with engine.begin() as connection:
        user = await connection.scalar(
            text(
                "INSERT INTO users (email, username, password_hash) "
                "VALUES ('a@b.c', 'tester', 'scrypt$x') RETURNING id"
            )
        )
        await connection.execute(
            text(
                "INSERT INTO saved_jobs (user_id, job_id) "
                "SELECT :user, id FROM jobs WHERE source_job_id = 'greenhouse:acme:3'"
            ),
            {"user": user},
        )

    # Acme's board now lists only job 1; Beta's fetch failed, so it is absent entirely.
    report = await prune_missing(engine, "employer_ats", [kept])
    assert (report.deleted, report.marked_removed) == (1, 1)
    async with engine.connect() as connection:
        rows = dict((await connection.execute(select(Job.source_job_id, Job.removed_at))).all())
    assert set(rows) == {"greenhouse:acme:1", "greenhouse:acme:3", "lever:beta:9"}
    assert rows["greenhouse:acme:3"] is not None and rows["lever:beta:9"] is None
    assert (await prune_missing(engine, "employer_ats", [])).deleted == 0

    def exercise() -> None:
        with TestClient(create_app(config)) as client:
            titles = {i["title"] for i in client.get("/platform/jobs?limit=20").json()["items"]}
            assert titles == {"greenhouse:acme:1", "lever:beta:9"}
            hits = client.post("/search", json={"query": "Python", "mode": "bm25", "top_k": 20})
            assert "greenhouse:acme:3" not in {i["title"] for i in hits.json()["items"]}
            assert client.get("/platform/overview").json()["listings"] == 2

    await asyncio.to_thread(exercise)

    # The source lists the saved job again: it is no longer marked removed.
    await import_records(engine, [saved], config)
    async with engine.connect() as connection:
        removed = await connection.scalar(
            select(Job.removed_at).where(Job.source_job_id == "greenhouse:acme:3")
        )
    assert removed is None


async def test_analytics_views_skip_removed_listings_and_public_hides_employer_ats(
    isolated_database: tuple[AsyncEngine, str], settings: Settings, record: JobRecord
) -> None:
    engine, url = isolated_database
    config = settings.model_copy(update={"database_url": SecretStr(url), "app_env": "local"})
    rows = [
        record.model_copy(
            update={
                "source": source,
                "source_job_id": name,
                "title": name,
                "description": record.description + " " + name,
            }
        )
        for source, name in (
            ("jobtech", "listed"),
            ("jobtech", "removed"),
            ("employer_ats", "employer:1"),
        )
    ]
    await import_records(engine, rows, config)
    async with engine.begin() as connection:
        await connection.execute(
            text("UPDATE jobs SET removed_at = now() WHERE source_job_id = 'removed'")
        )
        local = set(
            (await connection.execute(text("SELECT title FROM analytics_local_jobs"))).scalars()
        )
        public = set(
            (await connection.execute(text("SELECT title FROM analytics_public_jobs"))).scalars()
        )
        skills = await connection.scalar(
            text(
                "SELECT count(DISTINCT s.job_id) FROM analytics_local_job_skills s "
                "JOIN jobs j ON j.id = s.job_id WHERE j.source_job_id = 'removed'"
            )
        )
    assert local == {"listed", "employer:1"}
    assert public == {"listed"}
    assert skills == 0
