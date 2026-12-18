import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator


class HealthResponse(BaseModel):
    status: str
    application: str
    environment: str


class PatientCreate(BaseModel):
    code: str | None = Field(default=None, max_length=50)
    full_name: str = Field(min_length=1, max_length=200)
    phone: str | None = Field(default=None, max_length=50)
    primary_language: str = Field(default="English", max_length=20)
    marketing_consent: bool = False
    marketing_unsubscribed: bool = False


class PatientResponse(PatientCreate):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    created_at: datetime
    updated_at: datetime


class PatientUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=200)
    phone: str | None = Field(default=None, max_length=50)
    primary_language: str | None = Field(default=None, max_length=20)
    marketing_consent: bool | None = None
    marketing_unsubscribed: bool | None = None


class SupplierCreate(BaseModel):
    code: str | None = Field(default=None, max_length=50)
    name: str = Field(min_length=1, max_length=200)
    vat_number: str | None = Field(default=None, max_length=100)
    contact_name: str | None = Field(default=None, max_length=200)
    phone: str | None = Field(default=None, max_length=50)
    phone_secondary: str | None = Field(default=None, max_length=50)
    representative_name: str | None = Field(default=None, max_length=200)
    representative_phone: str | None = Field(default=None, max_length=50)
    email: str | None = Field(default=None, max_length=200)


class SupplierResponse(SupplierCreate):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    created_at: datetime
    updated_at: datetime


class SupplierPaymentCreate(BaseModel):
    supplier_id: uuid.UUID
    payment_invoice_number: str = Field(min_length=1, max_length=100)
    stock_invoice_number: str | None = Field(default=None, max_length=100)
    amount_paid_minor: int = Field(ge=0)
    outstanding_minor: int = Field(ge=0)
    payment_date: date


class SupplierPaymentResponse(SupplierPaymentCreate):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    created_at: datetime


class MedicineFields(BaseModel):
    brand_name: str = Field(min_length=1, max_length=250)
    generic_name: str | None = Field(default=None, max_length=250)
    active_ingredient: str | None = Field(default=None, max_length=250)
    strength: str | None = Field(default=None, max_length=100)
    dosage_form: str | None = Field(default=None, max_length=100)
    pack_size: str | None = Field(default=None, max_length=100)
    manufacturer: str | None = Field(default=None, max_length=200)


class MedicineCreate(MedicineFields):
    pass


class MedicineUpdate(BaseModel):
    brand_name: str | None = Field(default=None, min_length=1, max_length=250)
    generic_name: str | None = Field(default=None, max_length=250)
    active_ingredient: str | None = Field(default=None, max_length=250)
    strength: str | None = Field(default=None, max_length=100)
    dosage_form: str | None = Field(default=None, max_length=100)
    pack_size: str | None = Field(default=None, max_length=100)
    manufacturer: str | None = Field(default=None, max_length=200)


class MedicineImportRequest(BaseModel):
    records: list[dict[str, object]] = Field(max_length=10_000)


class MedicineResponse(MedicineFields):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    created_at: datetime
    updated_at: datetime


class PurchaseOrderLineCreate(BaseModel):
    medicine_id: uuid.UUID
    quantity_packs: int = Field(gt=0, le=1_000_000)


class PurchaseOrderCreate(BaseModel):
    lines: list[PurchaseOrderLineCreate] = Field(min_length=1, max_length=500)


class PurchaseOrderLineResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    medicine_id: uuid.UUID | None
    brand_name: str
    generic_name: str | None
    pack_size: str | None
    quantity_packs: int


class PurchaseOrderResponse(BaseModel):
    id: uuid.UUID
    order_number: str
    status: str
    created_at: datetime
    updated_at: datetime
    total_packs: int
    lines: list[PurchaseOrderLineResponse]


class ClinicalTreatmentFields(BaseModel):
    diagnosis: str = Field(min_length=1, max_length=250)
    synonyms: list[str] = Field(default_factory=list, max_length=30)
    generic_name: str = Field(min_length=1, max_length=250)
    brand_name: str | None = Field(default=None, max_length=250)
    strength: str | None = Field(default=None, max_length=150)
    dose: str | None = Field(default=None, max_length=250)
    route: str | None = Field(default=None, max_length=100)
    frequency: str | None = Field(default=None, max_length=250)
    duration: str | None = Field(default=None, max_length=250)
    patient_category: str = Field(pattern="^(adult|pediatric|pregnancy|unspecified)$")
    weight_based_dose: str | None = Field(default=None, max_length=250)
    treatment_option: str | None = Field(default=None, max_length=150)
    maximum_dose: str | None = Field(default=None, max_length=250)
    safety_notes: str | None = Field(default=None, max_length=2000)
    source_page: int = Field(ge=1)


class ClinicalTreatmentCreate(ClinicalTreatmentFields):
    reference_book_id: uuid.UUID
    verified: bool = False


class ClinicalTreatmentUpdate(BaseModel):
    diagnosis: str | None = Field(default=None, min_length=1, max_length=250)
    synonyms: list[str] | None = Field(default=None, max_length=30)
    generic_name: str | None = Field(default=None, min_length=1, max_length=250)
    brand_name: str | None = Field(default=None, max_length=250)
    strength: str | None = Field(default=None, max_length=150)
    dose: str | None = Field(default=None, max_length=250)
    route: str | None = Field(default=None, max_length=100)
    frequency: str | None = Field(default=None, max_length=250)
    duration: str | None = Field(default=None, max_length=250)
    patient_category: str | None = Field(default=None, pattern="^(adult|pediatric|pregnancy|unspecified)$")
    weight_based_dose: str | None = Field(default=None, max_length=250)
    treatment_option: str | None = Field(default=None, max_length=150)
    maximum_dose: str | None = Field(default=None, max_length=250)
    safety_notes: str | None = Field(default=None, max_length=2000)
    source_page: int | None = Field(default=None, ge=1)
    verified: bool | None = None


class ClinicalTreatmentResponse(ClinicalTreatmentFields):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    reference_book_id: uuid.UUID
    reference_title: str
    reference_edition: str | None
    reference_year: int | None
    potentially_outdated: bool
    verified: bool
    created_at: datetime
    updated_at: datetime


class ClinicalBookResponse(BaseModel):
    id: uuid.UUID
    title: str
    edition: str | None
    publication_year: int | None
    original_filename: str
    status: str
    page_count: int
    processed_pages: int
    processing_error: str | None
    potentially_outdated: bool
    draft_count: int
    verified_count: int
    created_at: datetime


class ClinicalBookUpdate(BaseModel):
    potentially_outdated: bool


class SaleLineCreate(BaseModel):
    description: str = Field(min_length=1, max_length=500)
    quantity: int = Field(gt=0, le=1_000_000)
    unit_price_minor: int = Field(ge=0)
    tax_minor: int = Field(default=0, ge=0)


class SaleCreate(BaseModel):
    patient_id: uuid.UUID | None = None
    receipt_number: str = Field(min_length=1, max_length=100)
    currency: str = Field(default="PKR", min_length=3, max_length=3)
    payment_method: str = Field(pattern="^(cash|card|bank|credit)$")
    amount_paid_minor: int = Field(ge=0)
    lines: list[SaleLineCreate] = Field(min_length=1)


class SaleResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    patient_id: uuid.UUID | None
    receipt_number: str
    currency: str
    payment_method: str
    subtotal_minor: int
    tax_minor: int
    total_minor: int
    amount_paid_minor: int
    change_minor: int
    status: str
    posted_at: datetime | None


class PatientCreditSaleLineCreate(BaseModel):
    medicine_id: uuid.UUID
    quantity: int = Field(gt=0, le=1_000_000)
    unit_price_minor: int = Field(ge=0, le=2_000_000_000)


class PatientCreditSaleCreate(BaseModel):
    patient_id: uuid.UUID
    idempotency_key: str = Field(min_length=1, max_length=100)
    lines: list[PatientCreditSaleLineCreate] = Field(min_length=1, max_length=500)


class PatientCreditPaymentCreate(BaseModel):
    patient_id: uuid.UUID
    idempotency_key: str = Field(min_length=1, max_length=100)
    amount_minor: int = Field(gt=0, le=2_000_000_000)
    payment_date: date
    payment_method: str = Field(pattern="^(cash|card|bank_transfer|other)$")
    credit_transaction_id: uuid.UUID | None = None
    allocate_fifo: bool = True
    reference: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=2000)


class PatientCreditAdjustmentCreate(BaseModel):
    credit_transaction_id: uuid.UUID
    direction: str = Field(pattern="^(increase|decrease)$")
    amount_minor: int = Field(gt=0, le=2_000_000_000)
    reason: str = Field(min_length=5, max_length=500)


class AccountCreate(BaseModel):
    code: str = Field(min_length=1, max_length=50)
    name: str = Field(min_length=1, max_length=200)
    account_type: str = Field(pattern="^(asset|liability|equity|revenue|expense)$")


class AccountResponse(AccountCreate):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    is_active: bool


class JournalLineCreate(BaseModel):
    account_id: uuid.UUID
    debit_minor: int = Field(default=0, ge=0)
    credit_minor: int = Field(default=0, ge=0)

    def model_post_init(self, __context: object) -> None:
        if (self.debit_minor > 0) == (self.credit_minor > 0):
            raise ValueError("A journal line must contain debit or credit, but not both")


class JournalEntryCreate(BaseModel):
    entry_number: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=500)
    entry_date: date
    lines: list[JournalLineCreate] = Field(min_length=2)


class JournalEntryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    entry_number: str
    description: str
    entry_date: date
    status: str
    posted_at: datetime | None


class CashCloseCreate(BaseModel):
    session_date: date
    opening_cash_minor: int = Field(ge=0)
    counted_cash_minor: int = Field(ge=0)
    expense_minor: int = Field(default=0, ge=0)
    expense_description: str | None = Field(default=None, max_length=500)


class CashCloseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    session_date: date
    opening_cash_minor: int
    expected_cash_minor: int
    counted_cash_minor: int
    variance_minor: int
    cash_sale_minor: int
    atm_sale_minor: int
    credit_sale_minor: int
    total_sale_minor: int
    expense_minor: int
    expense_description: str | None
    atm_balance_minor: int
    status: str


class MonthlyReconciliationSheetCreate(BaseModel):
    year: int = Field(ge=1900, le=2200)
    month: int = Field(ge=1, le=12)


class MonthlyReconciliationEntryUpsert(BaseModel):
    total_sale_minor: int = Field(ge=0, le=2_147_483_647)
    atm_sale_minor: int = Field(ge=0, le=2_147_483_647)
    expense_minor: int = Field(ge=0, le=2_147_483_647)

    @model_validator(mode="after")
    def validate_cash_breakdown(self):
        if self.atm_sale_minor > self.total_sale_minor:
            raise ValueError("ATM daily sale cannot exceed total daily sale")
        if self.expense_minor > self.total_sale_minor - self.atm_sale_minor:
            raise ValueError("Daily expenses cannot exceed the available cash balance")
        return self


class MonthlyReconciliationEntryResponse(BaseModel):
    day: int
    total_sale_minor: int
    atm_sale_minor: int
    expense_minor: int
    daily_balance_minor: int
    cumulative_balance_minor: int


class MonthlyReconciliationSheetResponse(BaseModel):
    id: uuid.UUID
    year: int
    month: int
    month_days: int
    entries: list[MonthlyReconciliationEntryResponse]
    total_monthly_sales_minor: int
    total_monthly_atm_sales_minor: int
    total_monthly_expenses_minor: int
    total_daily_balances_minor: int
    final_cumulative_balance_minor: int
    created_at: datetime
    updated_at: datetime


class MonthlyReconciliationHistoryResponse(BaseModel):
    id: uuid.UUID
    year: int
    month: int
    entry_count: int
    updated_at: datetime


class SmsCampaignCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    pharmacy_name: str = Field(
        default="Sama Al Dawa Pharmacy, Mushrifa Jeddah",
        min_length=1,
        max_length=300,
    )
    templates: dict[str, str] = Field(default_factory=dict)


class SmsCampaignResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    pharmacy_name: str
    status: str


class SyncOperationCreate(BaseModel):
    idempotency_key: str = Field(min_length=1, max_length=100)
    entity_type: str = Field(min_length=1, max_length=100)
    entity_id: str = Field(min_length=1, max_length=100)
    operation: str = Field(pattern="^(create|update|delete|post|reverse)$")
    payload: dict


class SyncOperationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    idempotency_key: str
    entity_type: str
    entity_id: str
    operation: str
    payload_hash: str
    status: str
    retry_count: int = 0
    last_error: str | None = None
    conflict_details: str | None = None
    applied_at: datetime | None = None


class RegisterUserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=100)
    display_name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=12, max_length=200)


class LoginCreate(BaseModel):
    username: str
    password: str


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in_minutes: int
