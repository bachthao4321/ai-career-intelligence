import json

import pytest

from app.ingestion import employers
from app.schemas.ingestion import JobRecord


def page(job_data: dict[str, object]) -> str:
    data = {"props": {"pageProps": {"job_data": job_data}}}
    return f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script>'


def test_vng_detail_keeps_structure_and_titles_requirements(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    html = page(
        {
            "description": (
                "<p><strong>About us</strong></p><ul><li>Build APIs</li><li>Run Kafka</li></ul>"
            ),
            "requirement": "<ul><li>3 years of Go</li></ul>",
        }
    )
    monkeypatch.setattr(employers, "get", lambda url: html)
    text = employers.vng_detail("123-role-vi")
    assert text is not None
    lines = [line for line in text.splitlines() if line.strip()]
    assert lines == ["About us", "Build APIs", "Run Kafka", "Yêu cầu công việc", "3 years of Go"]


def test_vng_detail_without_page_data_returns_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(employers, "get", lambda url: "<html>maintenance</html>")
    assert employers.vng_detail("x") is None
    monkeypatch.setattr(employers, "get", lambda url: page({}))
    assert employers.vng_detail("x") is None


def test_smartrecruiters_keeps_vietnam_it_postings_with_structured_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = "https://api.smartrecruiters.com/v1/companies/Grab/postings"
    summaries = [
        {
            "id": "1",
            "name": "Senior Backend Engineer",
            "ref": base + "/1",
            "releasedDate": "2026-11-30T00:00:00Z",
        },
        {"id": "2", "name": "Marketing Manager", "ref": base + "/2"},
        {"id": "3", "name": "Data Engineer", "ref": base + "/3"},
    ]
    details = {
        base + "/1": {
            "postingUrl": "https://jobs.smartrecruiters.com/Grab/1-backend",
            "location": {"city": "HCMC", "country": "vn"},
            "jobAd": {
                "sections": {
                    "companyDescription": {"title": "About", "text": "<p>Company blurb</p>"},
                    "jobDescription": {
                        "title": "Job Description",
                        "text": "<ul><li>Build APIs</li><li>Own services</li></ul>",
                    },
                    "qualifications": {"title": "Qualifications", "text": "<p>Go or Java</p>"},
                }
            },
        },
        # No description: skipped rather than imported empty.
        base + "/3": {
            "postingUrl": "https://jobs.smartrecruiters.com/Grab/3",
            "jobAd": {"sections": {}},
        },
    }
    requested: list[str] = []

    def fake_get(url: str) -> str:
        requested.append(url)
        if "?country=vn" in url:
            return json.dumps({"content": summaries, "totalFound": len(summaries)})
        return json.dumps(details[url])

    monkeypatch.setattr(employers, "get", fake_get)
    monkeypatch.setattr(employers, "SMARTRECRUITERS", (("Grab", "Grab"),))
    monkeypatch.setattr(employers.time, "sleep", lambda seconds: None)
    counts: dict[str, int | str] = {}
    rows = employers.smartrecruiters_jobs("2026-12-01T00:00:00+00:00", counts)

    assert counts == {"Grab": 1}
    assert base + "/2" not in requested  # non-IT titles never fetch details
    (row,) = rows
    assert row["source_job_id"] == "smartrecruiters:Grab:1"
    assert row["location"] == "HCMC, Vietnam"
    assert row["raw_payload"]["verified_country"] == "VN"
    assert "Company blurb" not in row["description"]
    JobRecord.model_validate(row)
    lines = row["description"].splitlines()
    assert "Job Description" in lines and "Build APIs" in lines and "Go or Java" in lines


def test_smartrecruiters_failure_only_zeroes_that_company(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(url: str) -> str:
        raise OSError("down")

    monkeypatch.setattr(employers, "get", broken)
    monkeypatch.setattr(employers, "SMARTRECRUITERS", (("Grab", "Grab"),))
    monkeypatch.setattr(employers.time, "sleep", lambda seconds: None)
    counts: dict[str, int | str] = {}
    assert employers.smartrecruiters_jobs("2026-12-01T00:00:00+00:00", counts) == []
    assert counts == {"Grab": "OSError"}


def test_workday_keeps_vietnam_it_postings_and_skips_unreadable_details(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api = "https://nab.wd3.myworkdayjobs.com/wday/cxs/nab/nab_careers"
    postings = [
        {"title": "Java Engineer - Payments", "externalPath": "/job/Hanoi/Java_JR1"},
        {"title": "Finance Controller", "externalPath": "/job/HCMC/Finance_JR2"},
        {"title": "Data Engineer", "externalPath": "/job/Sydney/Data_JR3"},
        {"title": "QA Engineer", "externalPath": "/job/HCMC/QA_JR4"},
    ]
    details = {
        "/job/Hanoi/Java_JR1": {
            "id": "a1",
            "jobReqId": "JR1",
            "location": "Capital Place, Hanoi, VNM",
            "country": {"descriptor": "Vietnam"},
            "jobDescription": "<p>Build payments</p><ul><li>Java</li><li>Kafka</li></ul>",
            "externalUrl": "https://nab.wd3.myworkdayjobs.com/nab_careers/job/Hanoi/Java_JR1",
            "startDate": "2026-11-20",
        },
        # Matched the "Vietnam" search text but the role is in Australia.
        "/job/Sydney/Data_JR3": {
            "id": "a3",
            "location": "Sydney",
            "country": {"descriptor": "Australia"},
            "jobDescription": "<p>Partner with our Vietnam hub</p>",
            "externalUrl": "https://example.invalid/3",
        },
    }
    bodies: list[dict[str, object]] = []

    def fake_get(url: str, body: bytes | None = None) -> str:
        if body is not None:
            bodies.append(json.loads(body))
            return json.dumps({"total": len(postings), "jobPostings": postings})
        path = url.removeprefix(api)
        if path not in details:
            raise OSError("detail unavailable")
        return json.dumps({"jobPostingInfo": details[path]})

    monkeypatch.setattr(employers, "get", fake_get)
    monkeypatch.setattr(
        employers, "WORKDAY", (("nab.wd3.myworkdayjobs.com", "nab", "nab_careers", "NAB"),)
    )
    monkeypatch.setattr(employers.time, "sleep", lambda seconds: None)
    counts: dict[str, int | str] = {}
    rows = employers.workday_jobs("2026-12-01T00:00:00+00:00", counts)

    assert counts == {"NAB": "1 (1 failed)"}
    assert bodies[0]["searchText"] == "Vietnam" and bodies[0]["offset"] == 0
    (row,) = rows
    assert row["source_job_id"] == "workday:nab:JR1"
    assert row["published_at"] == "2026-11-20T00:00:00Z"
    JobRecord.model_validate(row)  # the importer must accept what the fetcher produces
    assert row["description"].splitlines() == ["Build payments", "Java", "Kafka"]


def test_polite_get_waits_out_rate_limits_then_gives_up(monkeypatch: pytest.MonkeyPatch) -> None:
    from email.message import Message
    from urllib.error import HTTPError

    calls: list[str] = []
    waits: list[float] = []

    def limited(url: str, body: bytes | None = None) -> str:
        calls.append(url)
        headers = Message()
        headers["Retry-After"] = "3"
        if len(calls) < 3:
            raise HTTPError(url, 429, "Too Many Requests", headers, None)
        return "ok"

    monkeypatch.setattr(employers, "get", limited)
    monkeypatch.setattr(employers.time, "sleep", waits.append)
    assert employers.polite_get("https://example.invalid") == "ok"
    assert waits == [3, 3]

    def not_found(url: str, body: bytes | None = None) -> str:
        raise HTTPError(url, 404, "Not Found", Message(), None)

    monkeypatch.setattr(employers, "get", not_found)
    with pytest.raises(HTTPError):
        employers.polite_get("https://example.invalid")
