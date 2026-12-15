"""add pharmacy name to SMS campaigns

Revision ID: 20261215_010
Revises: 20261215_009
"""
from alembic import op
import sqlalchemy as sa

revision = "20261215_010"
down_revision = "20261215_009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("sms_campaigns") as batch:
        batch.add_column(
            sa.Column(
                "pharmacy_name",
                sa.String(length=300),
                nullable=False,
                server_default="Sama Al Dawa Pharmacy, Mushrifa Jeddah",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("sms_campaigns") as batch:
        batch.drop_column("pharmacy_name")
