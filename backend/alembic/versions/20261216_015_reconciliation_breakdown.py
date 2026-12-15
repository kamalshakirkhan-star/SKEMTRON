"""persist reconciliation sales and expense breakdown

Revision ID: 20261216_015
Revises: 20261215_014
"""
from alembic import op
import sqlalchemy as sa


revision = "20261216_015"
down_revision = "20261215_014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "cash_sessions",
        sa.Column("cash_sale_minor", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "cash_sessions",
        sa.Column("atm_sale_minor", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "cash_sessions",
        sa.Column("credit_sale_minor", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "cash_sessions",
        sa.Column("total_sale_minor", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "cash_sessions",
        sa.Column("expense_minor", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column("cash_sessions", sa.Column("expense_description", sa.String(length=500)))
    op.add_column(
        "cash_sessions",
        sa.Column("atm_balance_minor", sa.Integer(), server_default="0", nullable=False),
    )
def downgrade() -> None:
    op.drop_column("cash_sessions", "atm_balance_minor")
    op.drop_column("cash_sessions", "expense_description")
    op.drop_column("cash_sessions", "expense_minor")
    op.drop_column("cash_sessions", "total_sale_minor")
    op.drop_column("cash_sessions", "credit_sale_minor")
    op.drop_column("cash_sessions", "atm_sale_minor")
    op.drop_column("cash_sessions", "cash_sale_minor")
