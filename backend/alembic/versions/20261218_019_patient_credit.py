"""patient credit sales, allocations, and immutable ledger

Revision ID: 20261218_019
Revises: 20261217_018
"""
from alembic import op
import sqlalchemy as sa


revision = "20261218_019"
down_revision = "20261217_018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "patient_credit_transactions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("transaction_number", sa.String(length=100), nullable=False),
        sa.Column("idempotency_key", sa.String(length=100), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("patient_id", sa.Uuid(), nullable=False),
        sa.Column("sale_id", sa.Uuid(), nullable=False),
        sa.Column("total_minor", sa.Integer(), nullable=False),
        sa.Column("outstanding_minor", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("created_by", sa.Uuid()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("total_minor > 0", name="ck_credit_transaction_total_positive"),
        sa.CheckConstraint(
            "outstanding_minor >= 0",
            name="ck_credit_transaction_outstanding_nonnegative",
        ),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["patient_id"], ["patients.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["sale_id"], ["sales.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("transaction_number"),
        sa.UniqueConstraint("idempotency_key"),
        sa.UniqueConstraint("sale_id"),
    )
    op.create_index(
        "ix_patient_credit_transactions_patient_date",
        "patient_credit_transactions",
        ["patient_id", "created_at"],
    )
    op.create_index(
        "ix_patient_credit_transactions_outstanding",
        "patient_credit_transactions",
        ["patient_id", "outstanding_minor"],
    )

    op.create_table(
        "patient_credit_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("credit_transaction_id", sa.Uuid(), nullable=False),
        sa.Column("sale_line_id", sa.Uuid(), nullable=False),
        sa.Column("medicine_id", sa.Uuid()),
        sa.Column("description", sa.String(length=500), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price_minor", sa.Integer(), nullable=False),
        sa.Column("line_total_minor", sa.Integer(), nullable=False),
        sa.CheckConstraint("quantity > 0", name="ck_credit_item_quantity_positive"),
        sa.CheckConstraint("unit_price_minor >= 0", name="ck_credit_item_price_nonnegative"),
        sa.ForeignKeyConstraint(
            ["credit_transaction_id"],
            ["patient_credit_transactions.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(["medicine_id"], ["medicines.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["sale_line_id"], ["sale_lines.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("sale_line_id"),
    )
    op.create_index("ix_patient_credit_items_medicine", "patient_credit_items", ["medicine_id"])

    op.create_table(
        "patient_credit_payments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("payment_number", sa.String(length=100), nullable=False),
        sa.Column("idempotency_key", sa.String(length=100), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("patient_id", sa.Uuid(), nullable=False),
        sa.Column("amount_minor", sa.Integer(), nullable=False),
        sa.Column("outstanding_after_minor", sa.Integer(), nullable=False),
        sa.Column("payment_date", sa.Date(), nullable=False),
        sa.Column("payment_method", sa.String(length=30), nullable=False),
        sa.Column("reference", sa.String(length=200)),
        sa.Column("notes", sa.Text()),
        sa.Column("created_by", sa.Uuid()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("amount_minor > 0", name="ck_credit_payment_amount_positive"),
        sa.CheckConstraint(
            "outstanding_after_minor >= 0",
            name="ck_credit_payment_outstanding_nonnegative",
        ),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["patient_id"], ["patients.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("payment_number"),
        sa.UniqueConstraint("idempotency_key"),
    )
    op.create_index(
        "ix_patient_credit_payments_patient_date",
        "patient_credit_payments",
        ["patient_id", "payment_date"],
    )

    op.create_table(
        "patient_credit_allocations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("payment_id", sa.Uuid(), nullable=False),
        sa.Column("credit_transaction_id", sa.Uuid(), nullable=False),
        sa.Column("amount_minor", sa.Integer(), nullable=False),
        sa.CheckConstraint("amount_minor > 0", name="ck_credit_allocation_amount_positive"),
        sa.ForeignKeyConstraint(
            ["credit_transaction_id"],
            ["patient_credit_transactions.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(["payment_id"], ["patient_credit_payments.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("payment_id", "credit_transaction_id"),
    )
    op.create_index(
        "ix_patient_credit_allocations_transaction",
        "patient_credit_allocations",
        ["credit_transaction_id"],
    )

    op.create_table(
        "patient_credit_ledger_entries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("entry_number", sa.String(length=100), nullable=False),
        sa.Column("patient_id", sa.Uuid(), nullable=False),
        sa.Column("credit_transaction_id", sa.Uuid()),
        sa.Column("payment_id", sa.Uuid()),
        sa.Column("entry_type", sa.String(length=30), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=False),
        sa.Column("debit_minor", sa.Integer(), nullable=False),
        sa.Column("credit_minor", sa.Integer(), nullable=False),
        sa.Column("payment_method", sa.String(length=30)),
        sa.Column("created_by", sa.Uuid()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "(debit_minor > 0 AND credit_minor = 0) OR "
            "(credit_minor > 0 AND debit_minor = 0)",
            name="ck_credit_ledger_one_sided_amount",
        ),
        sa.ForeignKeyConstraint(
            ["credit_transaction_id"],
            ["patient_credit_transactions.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["payment_id"], ["patient_credit_payments.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["patient_id"], ["patients.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("entry_number"),
    )
    op.create_index(
        "ix_patient_credit_ledger_patient_date",
        "patient_credit_ledger_entries",
        ["patient_id", "created_at"],
    )
    op.create_index(
        "ix_patient_credit_ledger_type_date",
        "patient_credit_ledger_entries",
        ["entry_type", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_patient_credit_ledger_type_date", table_name="patient_credit_ledger_entries")
    op.drop_index("ix_patient_credit_ledger_patient_date", table_name="patient_credit_ledger_entries")
    op.drop_table("patient_credit_ledger_entries")
    op.drop_index("ix_patient_credit_allocations_transaction", table_name="patient_credit_allocations")
    op.drop_table("patient_credit_allocations")
    op.drop_index("ix_patient_credit_payments_patient_date", table_name="patient_credit_payments")
    op.drop_table("patient_credit_payments")
    op.drop_index("ix_patient_credit_items_medicine", table_name="patient_credit_items")
    op.drop_table("patient_credit_items")
    op.drop_index("ix_patient_credit_transactions_outstanding", table_name="patient_credit_transactions")
    op.drop_index("ix_patient_credit_transactions_patient_date", table_name="patient_credit_transactions")
    op.drop_table("patient_credit_transactions")
