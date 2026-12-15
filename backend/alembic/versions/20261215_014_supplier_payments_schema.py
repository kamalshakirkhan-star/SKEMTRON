"""supplier payment and outstanding records

Revision ID: 20261215_014
Revises: 20261215_013
"""
from alembic import op
import sqlalchemy as sa

revision = "20261215_014"
down_revision = "20261215_013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "supplier_payments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("supplier_id", sa.Uuid(), nullable=False),
        sa.Column("payment_invoice_number", sa.String(length=100), nullable=False),
        sa.Column("stock_invoice_number", sa.String(length=100)),
        sa.Column("amount_paid_minor", sa.Integer(), nullable=False),
        sa.Column("outstanding_minor", sa.Integer(), nullable=False),
        sa.Column("payment_date", sa.Date(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["supplier_id"], ["suppliers.id"]),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("supplier_payments")
