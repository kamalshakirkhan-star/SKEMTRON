"""SMS promotion management fields

Revision ID: 20261215_009
Revises: 20261215_008
"""
from alembic import op
import sqlalchemy as sa

revision = "20261215_009"
down_revision = "20261215_008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("patients") as batch:
        batch.add_column(
            sa.Column("marketing_unsubscribed", sa.Boolean(), nullable=False, server_default=sa.false())
        )

    with op.batch_alter_table("sms_campaigns") as batch:
        batch.add_column(
            sa.Column("templates_json", sa.Text(), nullable=False, server_default="{}")
        )

    with op.batch_alter_table("sms_messages") as batch:
        batch.add_column(sa.Column("provider_message_id", sa.String(length=200)))
        batch.add_column(sa.Column("error_message", sa.Text()))


def downgrade() -> None:
    with op.batch_alter_table("sms_messages") as batch:
        batch.drop_column("error_message")
        batch.drop_column("provider_message_id")
    with op.batch_alter_table("sms_campaigns") as batch:
        batch.drop_column("templates_json")
    with op.batch_alter_table("patients") as batch:
        batch.drop_column("marketing_unsubscribed")
