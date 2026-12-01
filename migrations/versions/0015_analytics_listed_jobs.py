"""Analytics views count only listings still on the source and match the app's source policy.

The public views predate employer ATS imports, so they kept personal-research
employer listings that the rest of the app hides outside local runs.
"""

from alembic import op

revision = "0015_analytics_listed_jobs"
down_revision = "0014_job_removed_at"
branch_labels = None
depends_on = None

PROTECTED_URL = r"^https?://([^/?#]*@)?([^/?#]*\.)?(itviec\.com|topcv\.vn)(:\d+)?(/|$)"
COLUMNS = (
    "SELECT j.id, j.source, j.title, j.company, j.location, j.workplace_type, "
    "j.content_hash, j.published_at, j.fetched_at "
)


def _prefix() -> str:
    conn = op.get_bind()
    schema = conn.exec_driver_sql("SELECT current_schema()").scalar_one()
    return conn.dialect.identifier_preparer.quote_identifier(schema) + "."


def _replace(public_sources: str, listed_only: bool) -> None:
    prefix = _prefix()
    conn = op.get_bind()
    for scope in ("local", "public"):
        predicates = []
        if scope == "public":
            predicates.append(f"j.source NOT IN ({public_sources})")
            predicates.append(f"j.source_url !~* '{PROTECTED_URL}'")
        if listed_only:
            predicates.append("j.removed_at IS NULL")
        # CREATE OR REPLACE keeps grants and the dependent skill and fact views.
        conn.exec_driver_sql(
            f"CREATE OR REPLACE VIEW {prefix}analytics_{scope}_jobs "
            f"WITH (security_barrier=true) AS {COLUMNS}"
            f"FROM {prefix}jobs j WHERE {' AND '.join(predicates) or 'TRUE'}"
        )


def upgrade() -> None:
    _replace("'itviec', 'topcv', 'employer_ats'", listed_only=True)


def downgrade() -> None:
    _replace("'itviec', 'topcv'", listed_only=False)
