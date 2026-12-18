"""add persistent monthly reconciliation sheets and entries

Revision ID: 20261219_020
Revises: 20261218_019
"""
from alembic import op
import sqlalchemy as sa


revision = "20261219_020"
down_revision = "20261218_019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "monthly_reconciliation_sheets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("month", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("year BETWEEN 1900 AND 2200", name="ck_reconciliation_sheet_year"),
        sa.CheckConstraint("month BETWEEN 1 AND 12", name="ck_reconciliation_sheet_month"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("year", "month", name="uq_reconciliation_sheet_year_month"),
    )
    op.create_table(
        "monthly_reconciliation_entries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("sheet_id", sa.Uuid(), nullable=False),
        sa.Column("day", sa.Integer(), nullable=False),
        sa.Column("total_sale_minor", sa.Integer(), nullable=False),
        sa.Column("atm_sale_minor", sa.Integer(), nullable=False),
        sa.Column("expense_minor", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("day BETWEEN 1 AND 31", name="ck_reconciliation_entry_day"),
        sa.CheckConstraint(
            "total_sale_minor >= 0",
            name="ck_reconciliation_total_nonnegative",
        ),
        sa.CheckConstraint(
            "atm_sale_minor >= 0",
            name="ck_reconciliation_atm_nonnegative",
        ),
        sa.CheckConstraint(
            "expense_minor >= 0",
            name="ck_reconciliation_expense_nonnegative",
        ),
        sa.CheckConstraint(
            "atm_sale_minor <= total_sale_minor",
            name="ck_reconciliation_atm_not_over_sales",
        ),
        sa.CheckConstraint(
            "expense_minor <= total_sale_minor - atm_sale_minor",
            name="ck_reconciliation_expense_within_cash",
        ),
        sa.ForeignKeyConstraint(
            ["sheet_id"],
            ["monthly_reconciliation_sheets.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("sheet_id", "day", name="uq_reconciliation_entry_sheet_day"),
    )


def downgrade() -> None:
    op.drop_table("monthly_reconciliation_entries")
    op.drop_table("monthly_reconciliation_sheets")
