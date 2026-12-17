"""add clinical reference books and treatments

Revision ID: 20261217_018
Revises: 20261216_017
"""
from alembic import op
import sqlalchemy as sa


revision = "20261217_018"
down_revision = "20261216_017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "clinical_reference_books",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=250), nullable=False),
        sa.Column("edition", sa.String(length=100)),
        sa.Column("publication_year", sa.Integer()),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("stored_path", sa.Text(), nullable=False),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=False),
        sa.Column("processed_pages", sa.Integer(), nullable=False),
        sa.Column("processing_error", sa.Text()),
        sa.Column("potentially_outdated", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("content_sha256"),
    )
    op.create_table(
        "clinical_treatments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("reference_book_id", sa.Uuid(), nullable=False),
        sa.Column("diagnosis", sa.String(length=250), nullable=False),
        sa.Column("normalized_diagnosis", sa.String(length=250), nullable=False),
        sa.Column("generic_name", sa.String(length=250), nullable=False),
        sa.Column("brand_name", sa.String(length=250)),
        sa.Column("strength", sa.String(length=150)),
        sa.Column("dose", sa.String(length=250)),
        sa.Column("route", sa.String(length=100)),
        sa.Column("frequency", sa.String(length=250)),
        sa.Column("duration", sa.String(length=250)),
        sa.Column("patient_category", sa.String(length=20), nullable=False),
        sa.Column("weight_based_dose", sa.String(length=250)),
        sa.Column("treatment_option", sa.String(length=150)),
        sa.Column("maximum_dose", sa.String(length=250)),
        sa.Column("safety_notes", sa.Text()),
        sa.Column("source_page", sa.Integer(), nullable=False),
        sa.Column("verified", sa.Boolean(), nullable=False),
        sa.Column("dedupe_key", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["reference_book_id"],
            ["clinical_reference_books.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("reference_book_id", "dedupe_key"),
    )
    op.create_index(
        "ix_clinical_treatments_diagnosis",
        "clinical_treatments",
        ["normalized_diagnosis"],
    )
    op.create_index(
        "ix_clinical_treatments_verified_category",
        "clinical_treatments",
        ["verified", "patient_category"],
    )
    op.create_table(
        "clinical_diagnosis_aliases",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("treatment_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=250), nullable=False),
        sa.Column("normalized_name", sa.String(length=250), nullable=False),
        sa.ForeignKeyConstraint(["treatment_id"], ["clinical_treatments.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("treatment_id", "normalized_name"),
    )
    op.create_index(
        "ix_clinical_diagnosis_aliases_name",
        "clinical_diagnosis_aliases",
        ["normalized_name"],
    )


def downgrade() -> None:
    op.drop_index("ix_clinical_diagnosis_aliases_name", table_name="clinical_diagnosis_aliases")
    op.drop_table("clinical_diagnosis_aliases")
    op.drop_index("ix_clinical_treatments_verified_category", table_name="clinical_treatments")
    op.drop_index("ix_clinical_treatments_diagnosis", table_name="clinical_treatments")
    op.drop_table("clinical_treatments")
    op.drop_table("clinical_reference_books")
