"""sync operation health and conflict fields

Revision ID: 20261215_011
Revises: 20261215_010
"""
from alembic import op
import sqlalchemy as sa

revision = "20261215_011"
down_revision = "20261215_010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("sync_operations") as batch:
        batch.add_column(sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("last_error", sa.Text()))
        batch.add_column(sa.Column("conflict_details", sa.Text()))
        batch.add_column(sa.Column("applied_at", sa.DateTime()))


def downgrade() -> None:
    with op.batch_alter_table("sync_operations") as batch:
        batch.drop_column("applied_at")
        batch.drop_column("conflict_details")
        batch.drop_column("last_error")
        batch.drop_column("retry_count")
