"""supplier profile and payment fields

Revision ID: 20261215_013
Revises: 20261215_012
"""
from alembic import op
import sqlalchemy as sa

revision = "20261215_013"
down_revision = "20261215_012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("suppliers") as batch:
        batch.add_column(sa.Column("vat_number", sa.String(length=100)))
        batch.add_column(sa.Column("phone_secondary", sa.String(length=50)))
        batch.add_column(sa.Column("representative_name", sa.String(length=200)))
        batch.add_column(sa.Column("representative_phone", sa.String(length=50)))


def downgrade() -> None:
    with op.batch_alter_table("suppliers") as batch:
        batch.drop_column("representative_phone")
        batch.drop_column("representative_name")
        batch.drop_column("phone_secondary")
        batch.drop_column("vat_number")
