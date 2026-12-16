"""add persistent medicines and purchase order drafts

Revision ID: 20261216_017
Revises: 20261216_016
"""
from alembic import op
import sqlalchemy as sa


revision = "20261216_017"
down_revision = "20261216_016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "medicines",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("brand_name", sa.String(length=250), nullable=False),
        sa.Column("generic_name", sa.String(length=250)),
        sa.Column("active_ingredient", sa.String(length=250)),
        sa.Column("strength", sa.String(length=100)),
        sa.Column("dosage_form", sa.String(length=100)),
        sa.Column("pack_size", sa.String(length=100)),
        sa.Column("manufacturer", sa.String(length=200)),
        sa.Column("dedupe_key", sa.String(length=900), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("dedupe_key"),
    )
    op.create_index("ix_medicines_brand_name", "medicines", ["brand_name"])
    op.create_index("ix_medicines_generic_name", "medicines", ["generic_name"])
    op.create_index("ix_medicines_active_ingredient", "medicines", ["active_ingredient"])

    op.create_table(
        "purchase_orders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("order_number", sa.String(length=50), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("order_number"),
    )
    op.create_table(
        "purchase_order_lines",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("purchase_order_id", sa.Uuid(), nullable=False),
        sa.Column("medicine_id", sa.Uuid()),
        sa.Column("brand_name", sa.String(length=250), nullable=False),
        sa.Column("generic_name", sa.String(length=250)),
        sa.Column("pack_size", sa.String(length=100)),
        sa.Column("quantity_packs", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["medicine_id"], ["medicines.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["purchase_order_id"], ["purchase_orders.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("purchase_order_lines")
    op.drop_table("purchase_orders")
    op.drop_index("ix_medicines_active_ingredient", table_name="medicines")
    op.drop_index("ix_medicines_generic_name", table_name="medicines")
    op.drop_index("ix_medicines_brand_name", table_name="medicines")
    op.drop_table("medicines")
