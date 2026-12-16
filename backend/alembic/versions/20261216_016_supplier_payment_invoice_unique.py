"""enforce unique supplier payment invoice references

Revision ID: 20261216_016
Revises: 20261216_015
"""
from alembic import op
import sqlalchemy as sa


revision = "20261216_016"
down_revision = "20261216_015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "uq_supplier_payment_invoice_per_supplier",
        "supplier_payments",
        ["supplier_id", sa.text("lower(payment_invoice_number)")],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(
        "uq_supplier_payment_invoice_per_supplier",
        table_name="supplier_payments",
    )
