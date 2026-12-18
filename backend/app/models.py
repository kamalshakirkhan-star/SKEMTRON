import uuid
from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def uuid_type():
    return UUID(as_uuid=True)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )


class User(Base, TimestampMixin):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    username: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)


class Role(Base, TimestampMixin):
    __tablename__ = "roles"

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)


class UserRole(Base):
    __tablename__ = "user_roles"
    __table_args__ = (UniqueConstraint("user_id", "role_id"),)

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(uuid_type(), ForeignKey("users.id"), nullable=False)
    role_id: Mapped[uuid.UUID] = mapped_column(uuid_type(), ForeignKey("roles.id"), nullable=False)


class Patient(Base, TimestampMixin):
    __tablename__ = "patients"

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(50))
    primary_language: Mapped[str] = mapped_column(String(20), default="English", nullable=False)
    marketing_consent: Mapped[bool] = mapped_column(default=False, nullable=False)
    marketing_unsubscribed: Mapped[bool] = mapped_column(default=False, nullable=False)


class Supplier(Base, TimestampMixin):
    __tablename__ = "suppliers"

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    vat_number: Mapped[str | None] = mapped_column(String(100))
    contact_name: Mapped[str | None] = mapped_column(String(200))
    phone: Mapped[str | None] = mapped_column(String(50))
    phone_secondary: Mapped[str | None] = mapped_column(String(50))
    representative_name: Mapped[str | None] = mapped_column(String(200))
    representative_phone: Mapped[str | None] = mapped_column(String(50))
    email: Mapped[str | None] = mapped_column(String(200))


class PurchaseInvoice(Base, TimestampMixin):
    __tablename__ = "purchase_invoices"
    __table_args__ = (
        UniqueConstraint("supplier_id", "invoice_number"),
    )

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    supplier_id: Mapped[uuid.UUID] = mapped_column(uuid_type(), ForeignKey("suppliers.id"), nullable=False)
    invoice_number: Mapped[str] = mapped_column(String(100), nullable=False)
    invoice_date: Mapped[date] = mapped_column(Date, nullable=False)
    due_date: Mapped[date | None] = mapped_column(Date)
    currency: Mapped[str] = mapped_column(String(3), default="PKR", nullable=False)
    subtotal_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    tax_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="draft", nullable=False)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime)
    reversal_of_id: Mapped[uuid.UUID | None] = mapped_column(uuid_type(), ForeignKey("purchase_invoices.id"))


class PurchaseInvoiceLine(Base):
    __tablename__ = "purchase_invoice_lines"

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    purchase_invoice_id: Mapped[uuid.UUID] = mapped_column(
        uuid_type(), ForeignKey("purchase_invoices.id"), nullable=False
    )
    description: Mapped[str] = mapped_column(String(500), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    tax_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    line_total_minor: Mapped[int] = mapped_column(Integer, nullable=False)


class SupplierPayment(Base, TimestampMixin):
    __tablename__ = "supplier_payments"
    __table_args__ = (
        Index(
            "uq_supplier_payment_invoice_per_supplier",
            "supplier_id",
            text("lower(payment_invoice_number)"),
            unique=True,
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    supplier_id: Mapped[uuid.UUID] = mapped_column(uuid_type(), ForeignKey("suppliers.id"), nullable=False)
    payment_invoice_number: Mapped[str] = mapped_column(String(100), nullable=False)
    stock_invoice_number: Mapped[str | None] = mapped_column(String(100))
    amount_paid_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    outstanding_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    payment_date: Mapped[date] = mapped_column(Date, nullable=False)


class Medicine(Base, TimestampMixin):
    __tablename__ = "medicines"

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    brand_name: Mapped[str] = mapped_column(String(250), nullable=False, index=True)
    generic_name: Mapped[str | None] = mapped_column(String(250), index=True)
    active_ingredient: Mapped[str | None] = mapped_column(String(250), index=True)
    strength: Mapped[str | None] = mapped_column(String(100))
    dosage_form: Mapped[str | None] = mapped_column(String(100))
    pack_size: Mapped[str | None] = mapped_column(String(100))
    manufacturer: Mapped[str | None] = mapped_column(String(200))
    dedupe_key: Mapped[str] = mapped_column(String(900), unique=True, nullable=False)


class PurchaseOrder(Base, TimestampMixin):
    __tablename__ = "purchase_orders"

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    order_number: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="draft", nullable=False)


class PurchaseOrderLine(Base):
    __tablename__ = "purchase_order_lines"

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    purchase_order_id: Mapped[uuid.UUID] = mapped_column(
        uuid_type(), ForeignKey("purchase_orders.id", ondelete="CASCADE"), nullable=False
    )
    medicine_id: Mapped[uuid.UUID | None] = mapped_column(
        uuid_type(), ForeignKey("medicines.id", ondelete="SET NULL")
    )
    brand_name: Mapped[str] = mapped_column(String(250), nullable=False)
    generic_name: Mapped[str | None] = mapped_column(String(250))
    pack_size: Mapped[str | None] = mapped_column(String(100))
    quantity_packs: Mapped[int] = mapped_column(Integer, nullable=False)


class ClinicalReferenceBook(Base, TimestampMixin):
    __tablename__ = "clinical_reference_books"

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    title: Mapped[str] = mapped_column(String(250), nullable=False)
    edition: Mapped[str | None] = mapped_column(String(100))
    publication_year: Mapped[int | None] = mapped_column(Integer)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    stored_path: Mapped[str] = mapped_column(Text, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="queued", nullable=False)
    page_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    processed_pages: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    processing_error: Mapped[str | None] = mapped_column(Text)
    potentially_outdated: Mapped[bool] = mapped_column(default=False, nullable=False)


class ClinicalTreatment(Base, TimestampMixin):
    __tablename__ = "clinical_treatments"
    __table_args__ = (
        UniqueConstraint("reference_book_id", "dedupe_key"),
        Index("ix_clinical_treatments_diagnosis", "normalized_diagnosis"),
        Index("ix_clinical_treatments_verified_category", "verified", "patient_category"),
    )

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    reference_book_id: Mapped[uuid.UUID] = mapped_column(
        uuid_type(), ForeignKey("clinical_reference_books.id", ondelete="RESTRICT"), nullable=False
    )
    diagnosis: Mapped[str] = mapped_column(String(250), nullable=False)
    normalized_diagnosis: Mapped[str] = mapped_column(String(250), nullable=False)
    generic_name: Mapped[str] = mapped_column(String(250), nullable=False)
    brand_name: Mapped[str | None] = mapped_column(String(250))
    strength: Mapped[str | None] = mapped_column(String(150))
    dose: Mapped[str | None] = mapped_column(String(250))
    route: Mapped[str | None] = mapped_column(String(100))
    frequency: Mapped[str | None] = mapped_column(String(250))
    duration: Mapped[str | None] = mapped_column(String(250))
    patient_category: Mapped[str] = mapped_column(String(20), nullable=False)
    weight_based_dose: Mapped[str | None] = mapped_column(String(250))
    treatment_option: Mapped[str | None] = mapped_column(String(150))
    maximum_dose: Mapped[str | None] = mapped_column(String(250))
    safety_notes: Mapped[str | None] = mapped_column(Text)
    source_page: Mapped[int] = mapped_column(Integer, nullable=False)
    verified: Mapped[bool] = mapped_column(default=False, nullable=False)
    dedupe_key: Mapped[str] = mapped_column(String(64), nullable=False)


class ClinicalDiagnosisAlias(Base):
    __tablename__ = "clinical_diagnosis_aliases"
    __table_args__ = (
        UniqueConstraint("treatment_id", "normalized_name"),
        Index("ix_clinical_diagnosis_aliases_name", "normalized_name"),
    )

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    treatment_id: Mapped[uuid.UUID] = mapped_column(
        uuid_type(), ForeignKey("clinical_treatments.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(250), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(250), nullable=False)


class Sale(Base, TimestampMixin):
    __tablename__ = "sales"

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    patient_id: Mapped[uuid.UUID | None] = mapped_column(uuid_type(), ForeignKey("patients.id"))
    receipt_number: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="PKR", nullable=False)
    payment_method: Mapped[str] = mapped_column(String(20), nullable=False)
    subtotal_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    tax_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    total_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    amount_paid_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    change_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="posted", nullable=False)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime)


class SaleLine(Base):
    __tablename__ = "sale_lines"

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    sale_id: Mapped[uuid.UUID] = mapped_column(uuid_type(), ForeignKey("sales.id"), nullable=False)
    description: Mapped[str] = mapped_column(String(500), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    tax_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    line_total_minor: Mapped[int] = mapped_column(Integer, nullable=False)


class PatientCreditTransaction(Base):
    __tablename__ = "patient_credit_transactions"
    __table_args__ = (
        Index("ix_patient_credit_transactions_patient_date", "patient_id", "created_at"),
        Index("ix_patient_credit_transactions_outstanding", "patient_id", "outstanding_minor"),
        UniqueConstraint("idempotency_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    transaction_number: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(100), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    patient_id: Mapped[uuid.UUID] = mapped_column(
        uuid_type(), ForeignKey("patients.id", ondelete="RESTRICT"), nullable=False
    )
    sale_id: Mapped[uuid.UUID] = mapped_column(
        uuid_type(), ForeignKey("sales.id", ondelete="RESTRICT"), unique=True, nullable=False
    )
    total_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    outstanding_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="SAR", nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(uuid_type(), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class PatientCreditItem(Base):
    __tablename__ = "patient_credit_items"
    __table_args__ = (Index("ix_patient_credit_items_medicine", "medicine_id"),)

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    credit_transaction_id: Mapped[uuid.UUID] = mapped_column(
        uuid_type(), ForeignKey("patient_credit_transactions.id", ondelete="RESTRICT"), nullable=False
    )
    sale_line_id: Mapped[uuid.UUID] = mapped_column(
        uuid_type(), ForeignKey("sale_lines.id", ondelete="RESTRICT"), unique=True, nullable=False
    )
    medicine_id: Mapped[uuid.UUID | None] = mapped_column(
        uuid_type(), ForeignKey("medicines.id", ondelete="SET NULL")
    )
    description: Mapped[str] = mapped_column(String(500), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    line_total_minor: Mapped[int] = mapped_column(Integer, nullable=False)


class PatientCreditPayment(Base):
    __tablename__ = "patient_credit_payments"
    __table_args__ = (
        Index("ix_patient_credit_payments_patient_date", "patient_id", "payment_date"),
        UniqueConstraint("idempotency_key"),
    )

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    payment_number: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(100), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    patient_id: Mapped[uuid.UUID] = mapped_column(
        uuid_type(), ForeignKey("patients.id", ondelete="RESTRICT"), nullable=False
    )
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    outstanding_after_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    payment_date: Mapped[date] = mapped_column(Date, nullable=False)
    payment_method: Mapped[str] = mapped_column(String(30), nullable=False)
    reference: Mapped[str | None] = mapped_column(String(200))
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(uuid_type(), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class PatientCreditAllocation(Base):
    __tablename__ = "patient_credit_allocations"
    __table_args__ = (
        UniqueConstraint("payment_id", "credit_transaction_id"),
        Index("ix_patient_credit_allocations_transaction", "credit_transaction_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    payment_id: Mapped[uuid.UUID] = mapped_column(
        uuid_type(), ForeignKey("patient_credit_payments.id", ondelete="RESTRICT"), nullable=False
    )
    credit_transaction_id: Mapped[uuid.UUID] = mapped_column(
        uuid_type(), ForeignKey("patient_credit_transactions.id", ondelete="RESTRICT"), nullable=False
    )
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)


class PatientCreditLedgerEntry(Base):
    __tablename__ = "patient_credit_ledger_entries"
    __table_args__ = (
        Index("ix_patient_credit_ledger_patient_date", "patient_id", "created_at"),
        Index("ix_patient_credit_ledger_type_date", "entry_type", "created_at"),
        UniqueConstraint("entry_number"),
    )

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    entry_number: Mapped[str] = mapped_column(String(100), nullable=False)
    patient_id: Mapped[uuid.UUID] = mapped_column(
        uuid_type(), ForeignKey("patients.id", ondelete="RESTRICT"), nullable=False
    )
    credit_transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        uuid_type(), ForeignKey("patient_credit_transactions.id", ondelete="RESTRICT")
    )
    payment_id: Mapped[uuid.UUID | None] = mapped_column(
        uuid_type(), ForeignKey("patient_credit_payments.id", ondelete="RESTRICT")
    )
    entry_type: Mapped[str] = mapped_column(String(30), nullable=False)
    description: Mapped[str] = mapped_column(String(500), nullable=False)
    debit_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    credit_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    payment_method: Mapped[str | None] = mapped_column(String(30))
    created_by: Mapped[uuid.UUID | None] = mapped_column(uuid_type(), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class Account(Base, TimestampMixin):
    __tablename__ = "accounts"

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    account_type: Mapped[str] = mapped_column(String(30), nullable=False)
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)


class JournalEntry(Base, TimestampMixin):
    __tablename__ = "journal_entries"

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    entry_number: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(String(500), nullable=False)
    entry_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="posted", nullable=False)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime)
    reversal_of_id: Mapped[uuid.UUID | None] = mapped_column(uuid_type(), ForeignKey("journal_entries.id"))


class JournalLine(Base):
    __tablename__ = "journal_lines"

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    journal_entry_id: Mapped[uuid.UUID] = mapped_column(uuid_type(), ForeignKey("journal_entries.id"), nullable=False)
    account_id: Mapped[uuid.UUID] = mapped_column(uuid_type(), ForeignKey("accounts.id"), nullable=False)
    debit_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    credit_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class CashSession(Base, TimestampMixin):
    __tablename__ = "cash_sessions"

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    session_date: Mapped[date] = mapped_column(Date, nullable=False)
    opening_cash_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    expected_cash_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    counted_cash_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    variance_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    cash_sale_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    atm_sale_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    credit_sale_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_sale_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    expense_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    expense_description: Mapped[str | None] = mapped_column(String(500))
    atm_balance_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)


class MonthlyReconciliationSheet(Base, TimestampMixin):
    __tablename__ = "monthly_reconciliation_sheets"
    __table_args__ = (
        UniqueConstraint("year", "month", name="uq_reconciliation_sheet_year_month"),
        CheckConstraint("year BETWEEN 1900 AND 2200", name="ck_reconciliation_sheet_year"),
        CheckConstraint("month BETWEEN 1 AND 12", name="ck_reconciliation_sheet_month"),
    )

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    month: Mapped[int] = mapped_column(Integer, nullable=False)


class MonthlyReconciliationEntry(Base, TimestampMixin):
    __tablename__ = "monthly_reconciliation_entries"
    __table_args__ = (
        UniqueConstraint("sheet_id", "day", name="uq_reconciliation_entry_sheet_day"),
        CheckConstraint("day BETWEEN 1 AND 31", name="ck_reconciliation_entry_day"),
        CheckConstraint("total_sale_minor >= 0", name="ck_reconciliation_total_nonnegative"),
        CheckConstraint("atm_sale_minor >= 0", name="ck_reconciliation_atm_nonnegative"),
        CheckConstraint("expense_minor >= 0", name="ck_reconciliation_expense_nonnegative"),
        CheckConstraint(
            "atm_sale_minor <= total_sale_minor",
            name="ck_reconciliation_atm_not_over_sales",
        ),
        CheckConstraint(
            "expense_minor <= total_sale_minor - atm_sale_minor",
            name="ck_reconciliation_expense_within_cash",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    sheet_id: Mapped[uuid.UUID] = mapped_column(
        uuid_type(),
        ForeignKey("monthly_reconciliation_sheets.id", ondelete="RESTRICT"),
        nullable=False,
    )
    day: Mapped[int] = mapped_column(Integer, nullable=False)
    total_sale_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    atm_sale_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    expense_minor: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class CardTransaction(Base, TimestampMixin):
    __tablename__ = "card_transactions"

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID | None] = mapped_column(uuid_type(), ForeignKey("cash_sessions.id"))
    reference: Mapped[str] = mapped_column(String(100), nullable=False)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    approved: Mapped[bool] = mapped_column(default=True, nullable=False)


class SmsCampaign(Base, TimestampMixin):
    __tablename__ = "sms_campaigns"

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    pharmacy_name: Mapped[str] = mapped_column(
        String(300),
        default="Sama Al Dawa Pharmacy, Mushrifa Jeddah",
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(20), default="draft", nullable=False)
    templates_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)


class SmsMessage(Base, TimestampMixin):
    __tablename__ = "sms_messages"
    __table_args__ = (UniqueConstraint("campaign_id", "patient_id"),)

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    campaign_id: Mapped[uuid.UUID] = mapped_column(uuid_type(), ForeignKey("sms_campaigns.id"), nullable=False)
    patient_id: Mapped[uuid.UUID] = mapped_column(uuid_type(), ForeignKey("patients.id"), nullable=False)
    language: Mapped[str] = mapped_column(String(20), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    provider_message_id: Mapped[str | None] = mapped_column(String(200))
    error_message: Mapped[str | None] = mapped_column(Text)


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(uuid_type(), ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(100), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(100), nullable=False)
    details: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class SyncOperation(Base):
    __tablename__ = "sync_operations"
    __table_args__ = (UniqueConstraint("idempotency_key"),)

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    idempotency_key: Mapped[str] = mapped_column(String(100), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(100), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(100), nullable=False)
    operation: Mapped[str] = mapped_column(String(30), nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="pending", nullable=False)
    retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text)
    conflict_details: Mapped[str | None] = mapped_column(Text)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)


class SyncSchedule(Base, TimestampMixin):
    __tablename__ = "sync_schedules"

    id: Mapped[uuid.UUID] = mapped_column(uuid_type(), primary_key=True, default=uuid.uuid4)
    enabled: Mapped[bool] = mapped_column(default=False, nullable=False)
    scheduled_time: Mapped[str] = mapped_column(String(5), default="02:00", nullable=False)
    timezone_name: Mapped[str] = mapped_column(String(100), default="Asia/Riyadh", nullable=False)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_run_status: Mapped[str | None] = mapped_column(String(30))
