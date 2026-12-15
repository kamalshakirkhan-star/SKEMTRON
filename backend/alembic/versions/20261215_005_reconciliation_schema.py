"""daily reconciliation schema

Revision ID: 20261215_005
Revises: 20261215_004
"""
from alembic import op
import sqlalchemy as sa

revision = "20261215_005"
down_revision = "20261215_004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "cash_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_date", sa.Date(), nullable=False),
        sa.Column("opening_cash_minor", sa.Integer(), nullable=False),
        sa.Column("expected_cash_minor", sa.Integer(), nullable=False),
        sa.Column("counted_cash_minor", sa.Integer(), nullable=False),
        sa.Column("variance_minor", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "card_transactions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid()),
        sa.Column("reference", sa.String(length=100), nullable=False),
        sa.Column("amount_minor", sa.Integer(), nullable=False),
        sa.Column("approved", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["cash_sessions.id"]),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("card_transactions")
    op.drop_table("cash_sessions")
