"""automatic synchronization schedule

Revision ID: 20261215_012
Revises: 20261215_011
"""
from alembic import op
import sqlalchemy as sa

revision = "20261215_012"
down_revision = "20261215_011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "sync_schedules" not in inspector.get_table_names():
        op.create_table(
            "sync_schedules",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("enabled", sa.Boolean(), nullable=False),
            sa.Column("scheduled_time", sa.String(length=5), nullable=False),
            sa.Column("timezone_name", sa.String(length=100), nullable=False),
            sa.Column("last_run_at", sa.DateTime()),
            sa.Column("last_run_status", sa.String(length=30)),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "sync_schedules" in inspector.get_table_names():
        op.drop_table("sync_schedules")
