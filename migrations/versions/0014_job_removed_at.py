"""Mark listings that disappeared from their source but are still saved by a user."""

import sqlalchemy as sa
from alembic import op

revision = "0014_job_removed_at"
down_revision = "0013_usernames"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("jobs", "removed_at")
