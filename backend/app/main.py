from pathlib import Path
from calendar import monthrange
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from difflib import SequenceMatcher
from io import BytesIO
import hashlib
import json
import logging
import jwt
import os
import shutil
import tempfile
import sqlite3
import secrets
import pytesseract
import pypdfium2 as pdfium
import uuid
import gc
import httpx
import re
import zipfile
import stat
from pathlib import PurePosixPath
from zoneinfo import ZoneInfo
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, status, UploadFile, File, Header, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, FileResponse, Response
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from sqlalchemy import and_, or_, func, text, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session
from pydantic import ValidationError
from alembic.config import Config
from alembic.script import ScriptDirectory

from app.config import settings
from app.database import engine, get_backup_directories, get_backup_directory, get_db, SessionLocal
from app.models import (
    Account,
    CardTransaction,
    CashSession,
    MonthlyReconciliationEntry,
    MonthlyReconciliationSheet,
    ClinicalDiagnosisAlias,
    ClinicalReferenceBook,
    ClinicalTreatment,
    SmsCampaign,
    SmsMessage,
    SyncOperation,
    SyncSchedule,
    User,
    Role,
    UserRole,
    JournalEntry,
    JournalLine,
    Medicine,
    Patient,
    PurchaseInvoice,
    PurchaseOrder,
    PurchaseOrderLine,
    Sale,
    SaleLine,
    PatientCreditAllocation,
    PatientCreditItem,
    PatientCreditLedgerEntry,
    PatientCreditPayment,
    PatientCreditTransaction,
    Supplier,
    SupplierPayment,
)
from app.schemas import (
    HealthResponse,
    PatientCreate,
    PatientResponse,
    PatientUpdate,
    SaleCreate,
    SaleResponse,
    PatientCreditSaleCreate,
    PatientCreditPaymentCreate,
    PatientCreditAdjustmentCreate,
    AccountCreate,
    AccountResponse,
    CashCloseCreate,
    CashCloseResponse,
    MonthlyReconciliationEntryUpsert,
    MonthlyReconciliationHistoryResponse,
    MonthlyReconciliationSheetCreate,
    MonthlyReconciliationSheetResponse,
    SmsCampaignCreate,
    SmsCampaignResponse,
    SyncOperationCreate,
    SyncOperationResponse,
    RegisterUserCreate,
    LoginCreate,
    LoginResponse,
    JournalEntryCreate,
    JournalEntryResponse,
    MedicineCreate,
    MedicineImportRequest,
    MedicineResponse,
    MedicineUpdate,
    PurchaseOrderCreate,
    PurchaseOrderResponse,
    ClinicalBookResponse,
    ClinicalBookUpdate,
    ClinicalTreatmentCreate,
    ClinicalTreatmentResponse,
    ClinicalTreatmentUpdate,
    SupplierCreate,
    SupplierResponse,
    SupplierPaymentCreate,
    SupplierPaymentResponse,
)
from app.medicine_import import (
    MAX_FILE_BYTES,
    MedicineFileError,
    extract_medicines,
)
from app.clinical_reference_service import (
    normalize_diagnosis,
    process_clinical_reference_book,
    refresh_treatment_aliases,
    reference_storage_directory,
    treatment_dedupe_key,
)

BUSINESS_TIMEZONE = ZoneInfo("Asia/Riyadh")

logger = logging.getLogger(__name__)


def partial_search_condition(
    search: str,
    text_columns: tuple,
    phone_columns: tuple = (),
):
    terms = [term for term in search.strip().split() if term]
    conditions = []
    for term in terms:
        escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{escaped}%"
        matches = [column.ilike(pattern, escape="\\") for column in text_columns]
        if term.isdigit() and phone_columns:
            for column in phone_columns:
                normalized_phone = column
                for separator in ("+", "-", " ", "(", ")", "."):
                    normalized_phone = func.replace(normalized_phone, separator, "")
                matches.append(normalized_phone.like(f"%{term}%"))
        else:
            matches.extend(
                column.ilike(pattern, escape="\\")
                for column in phone_columns
            )
        conditions.append(or_(*matches))
    return and_(*conditions) if conditions else None


def fuzzy_medicine_search(db: Session, search: str, limit: int, offset: int) -> list[Medicine]:
    terms = [term.casefold() for term in search.split() if len(term) >= 3]
    if not terms or len(terms) != len(search.split()) or offset:
        return []

    ranked: list[tuple[float, Medicine]] = []
    for medicine in db.query(Medicine).all():
        fields = [
            medicine.brand_name,
            medicine.generic_name,
            medicine.active_ingredient,
            medicine.strength,
            medicine.dosage_form,
            medicine.pack_size,
            medicine.manufacturer,
        ]
        values = [value.casefold() for value in fields if value]
        words = [word for value in values for word in re.findall(r"[a-z0-9]+", value)]
        scores: list[float] = []
        for term in terms:
            if any(term in value for value in values):
                scores.append(1.0)
                continue
            if term.isdigit():
                scores.append(0.0)
                continue
            scores.append(max(
                (SequenceMatcher(None, term, word).ratio() for word in words),
                default=0.0,
            ))
        if scores and min(scores) >= 0.72:
            ranked.append((sum(scores) / len(scores), medicine))

    ranked.sort(key=lambda result: (-result[0], result[1].brand_name.casefold(), str(result[1].id)))
    return [medicine for _, medicine in ranked[offset:offset + limit]]

if os.getenv("SKEMTRON_TESSERACT_CMD"):
    pytesseract.pytesseract.tesseract_cmd = os.environ["SKEMTRON_TESSERACT_CMD"]


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        *settings.cors_origins,
        "http://127.0.0.1:5173",
        "http://127.0.0.1:4174",
        "http://localhost:4174",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def require_roles(*required_roles: str):
    def dependency(
        authorization: str = Header(default="", alias="Authorization"),
        db: Session = Depends(get_db),
    ):
        if settings.environment == "local" and not authorization:
            return None
        if not authorization.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="Bearer authentication required")
        token = authorization.removeprefix("Bearer ").strip()
        try:
            claims = jwt.decode(token, settings.auth_secret, algorithms=["HS256"])
            user = db.get(User, uuid.UUID(claims["sub"]))
        except (jwt.PyJWTError, KeyError, ValueError) as exc:
            raise HTTPException(status_code=401, detail="Invalid or expired token") from exc
        if not user or not user.is_active:
            raise HTTPException(status_code=401, detail="Invalid or inactive user")
        role_names = (
            db.query(Role.name)
            .join(UserRole, UserRole.role_id == Role.id)
            .filter(UserRole.user_id == user.id)
            .all()
        )
        granted = {row[0] for row in role_names}
        if settings.environment == "local" and len(db.query(User).all()) == 1:
            owner_role = db.query(Role).filter(Role.name == "Owner / Administrator").first()
            if not owner_role:
                owner_role = Role(
                    name="Owner / Administrator",
                    description="Full administrative access",
                )
                db.add(owner_role)
                db.flush()
            existing_assignment = db.query(UserRole).filter(
                UserRole.user_id == user.id,
                UserRole.role_id == owner_role.id,
            ).first()
            if not existing_assignment:
                db.add(UserRole(user_id=user.id, role_id=owner_role.id))
                db.commit()
            granted.add("Owner / Administrator")
        if "Owner / Administrator" not in granted and not granted.intersection(required_roles):
            raise HTTPException(status_code=403, detail="Insufficient role permissions")
        return user

    return dependency


@app.get("/api/health", response_model=HealthResponse)
def health(db: Session = Depends(get_db)):
    try:
        revision = db.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()
        expected_revision = get_schema_head()
    except SQLAlchemyError as exc:
        logger.exception("Database health check failed")
        raise HTTPException(
            status_code=503,
            detail="Database is unavailable or migrations have not been applied",
        ) from exc
    if revision != expected_revision:
        logger.error("Database schema is not current")
        raise HTTPException(
            status_code=503,
            detail="Database migrations are required before the application can start",
        )
    db.execute(text("SELECT 1"))
    return HealthResponse(
        status="ok",
        application=settings.app_name,
        environment=settings.environment,
    )


@lru_cache(maxsize=1)
def get_schema_head() -> str:
    config_path = Path(__file__).resolve().parents[1] / "alembic.ini"
    config = Config(str(config_path))
    head = ScriptDirectory.from_config(config).get_current_head()
    if not head:
        raise RuntimeError("No current Alembic migration head is configured")
    return head


@app.post("/api/patients", response_model=PatientResponse, status_code=status.HTTP_201_CREATED)
def create_patient(
    payload: PatientCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Pharmacist")),
):
    full_name = payload.full_name.strip()
    name_parts = full_name.split()
    if len(name_parts) < 2:
        raise HTTPException(
            status_code=422,
            detail="Enter a full name with both first name and last name",
        )

    normalized_phone = "".join(character for character in (payload.phone or "") if character.isdigit())
    if normalized_phone:
        phone_matches = db.query(Patient).filter(Patient.phone.is_not(None)).all()
        for patient_record in phone_matches:
            existing_phone = "".join(
                character for character in (patient_record.phone or "") if character.isdigit()
            )
            if existing_phone and existing_phone == normalized_phone:
                raise HTTPException(
                    status_code=409,
                    detail="A patient is already registered with this mobile number",
                )

    existing_codes = db.query(Patient.code).all()
    used_numbers: set[int] = set()
    for (existing_code,) in existing_codes:
        if existing_code:
            suffix = existing_code[-3:]
            if suffix.isdigit():
                used_numbers.add(int(suffix))

    sequence = 0
    while sequence in used_numbers:
        sequence += 1

    first_initial = name_parts[0][0].upper()
    last_initial = name_parts[-1][0].upper()
    prefix = f"{first_initial}{last_initial}"

    patient = Patient(**payload.model_dump(exclude={"code"}))
    patient.code = f"{prefix}{sequence:03d}"
    patient.full_name = full_name
    patient.phone = payload.phone.strip() if payload.phone else None
    db.add(patient)
    db.commit()
    db.refresh(patient)
    return patient


@app.get("/api/patients", response_model=list[PatientResponse])
def list_patients(
    search: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    query = db.query(Patient)
    if search:
        condition = partial_search_condition(
            search, (Patient.code, Patient.full_name), (Patient.phone,)
        )
        if condition is not None:
            query = query.filter(condition)
    return query.order_by(Patient.full_name.asc()).offset(offset).limit(limit).all()


@app.get("/api/patients/{patient_id}", response_model=PatientResponse)
def get_patient(patient_id: str, db: Session = Depends(get_db)):
    import uuid

    try:
        parsed_id = uuid.UUID(patient_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Patient not found") from exc

    patient = db.get(Patient, parsed_id)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")
    return patient


@app.patch("/api/patients/{patient_id}", response_model=PatientResponse)
def update_patient(patient_id: str, payload: PatientUpdate, db: Session = Depends(get_db)):
    import uuid

    try:
        parsed_id = uuid.UUID(patient_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Patient not found") from exc

    patient = db.get(Patient, parsed_id)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")

    changes = payload.model_dump(exclude_unset=True)
    if "full_name" in changes:
        changes["full_name"] = changes["full_name"].strip()
    for field, value in changes.items():
        setattr(patient, field, value)

    db.commit()
    db.refresh(patient)
    return patient


@app.post("/api/suppliers", response_model=SupplierResponse, status_code=status.HTTP_201_CREATED)
def create_supplier(
    payload: SupplierCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager")),
):
    existing = db.query(Supplier).filter(Supplier.name.ilike(payload.name.strip())).first()
    if existing:
        raise HTTPException(status_code=409, detail="A supplier with this name already exists")

    existing_codes = db.query(Supplier.code).all()
    used_numbers = set()
    for (existing_code,) in existing_codes:
        if existing_code and existing_code[-3:].isdigit():
            used_numbers.add(int(existing_code[-3:]))
    sequence = 0
    while sequence in used_numbers:
        sequence += 1

    supplier = Supplier(**payload.model_dump(exclude={"code"}))
    supplier.code = f"SKEM{sequence:03d}"
    supplier.name = payload.name.strip()
    db.add(supplier)
    db.commit()
    db.refresh(supplier)
    return supplier


@app.get("/api/suppliers", response_model=list[SupplierResponse])
def list_suppliers(
    search: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    query = db.query(Supplier)
    if search:
        condition = partial_search_condition(
            search,
            (Supplier.code, Supplier.name, Supplier.vat_number),
            (Supplier.phone, Supplier.phone_secondary, Supplier.representative_phone),
        )
        if condition is not None:
            query = query.filter(condition)
    return query.order_by(Supplier.name.asc()).offset(offset).limit(limit).all()


@app.post("/api/supplier-payments", response_model=SupplierPaymentResponse, status_code=status.HTTP_201_CREATED)
def create_supplier_payment(payload: SupplierPaymentCreate, db: Session = Depends(get_db)):
    if not db.get(Supplier, payload.supplier_id):
        raise HTTPException(status_code=404, detail="Supplier not found")
    payment_invoice_number = payload.payment_invoice_number.strip()
    existing = db.query(SupplierPayment).filter(
        SupplierPayment.supplier_id == payload.supplier_id,
        func.lower(SupplierPayment.payment_invoice_number) == payment_invoice_number.lower(),
    ).first()
    if existing:
        raise HTTPException(
            status_code=409,
            detail="This payment invoice number has already been used for this supplier",
        )

    payment = SupplierPayment(
        **payload.model_dump(exclude={"payment_invoice_number"}),
        payment_invoice_number=payment_invoice_number,
    )
    db.add(payment)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        duplicate = db.query(SupplierPayment).filter(
            SupplierPayment.supplier_id == payload.supplier_id,
            func.lower(SupplierPayment.payment_invoice_number) == payment_invoice_number.lower(),
        ).first()
        if duplicate:
            raise HTTPException(
                status_code=409,
                detail="This payment invoice number has already been used for this supplier",
            ) from exc
        raise
    db.refresh(payment)
    return payment


@app.get("/api/supplier-payments")
def list_supplier_payments(
    supplier_id: str | None = None,
    db: Session = Depends(get_db),
):
    import uuid
    query = db.query(SupplierPayment)
    if supplier_id:
        try:
            parsed_id = uuid.UUID(supplier_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail="Supplier not found") from exc
        query = query.filter(SupplierPayment.supplier_id == parsed_id)

    payments = query.order_by(SupplierPayment.payment_date.desc(), SupplierPayment.created_at.desc()).all()
    suppliers = {supplier.id: supplier for supplier in db.query(Supplier).all()}
    total_paid = sum(payment.amount_paid_minor for payment in payments)
    total_outstanding = sum(payment.outstanding_minor for payment in payments)
    return {
        "totals": {
            "paid_minor": total_paid,
            "outstanding_minor": total_outstanding,
        },
        "suppliers": [
            {
                "id": str(payment.id),
                "supplier_id": str(payment.supplier_id),
                "supplier_name": suppliers[payment.supplier_id].name if payment.supplier_id in suppliers else "",
                "supplier_code": suppliers[payment.supplier_id].code if payment.supplier_id in suppliers else "",
                "payment_invoice_number": payment.payment_invoice_number,
                "stock_invoice_number": payment.stock_invoice_number,
                "amount_paid_minor": payment.amount_paid_minor,
                "outstanding_minor": payment.outstanding_minor,
                "payment_date": payment.payment_date.isoformat(),
                "created_at": payment.created_at.isoformat(),
            }
            for payment in payments
        ],
    }


def normalized_medicine_value(value: str | None) -> str:
    return " ".join((value or "").casefold().split())


def medicine_dedupe_key(values: dict[str, str | None]) -> str:
    identity = "\x1f".join(
        normalized_medicine_value(values.get(field))
        for field in (
            "brand_name",
            "generic_name",
            "active_ingredient",
            "strength",
            "dosage_form",
            "pack_size",
        )
    )
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def cleaned_medicine_values(values: dict[str, str | None]) -> dict[str, str | None]:
    return {
        key: value.strip() if isinstance(value, str) and value.strip() else None
        for key, value in values.items()
    }


def _existing_medicine_keys(db: Session, keys: set[str]) -> set[str]:
    existing: set[str] = set()
    key_list = list(keys)
    for start in range(0, len(key_list), 500):
        batch = key_list[start : start + 500]
        existing.update(
            row[0]
            for row in db.query(Medicine.dedupe_key)
            .filter(Medicine.dedupe_key.in_(batch))
            .all()
        )
    return existing


def _make_medicine_workbook(title: str, details: list[str], headers: list[str], rows: list[list[object]]):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Purchase Order" if title == "Purchase Order" else "Medicine Database"
    thin_border = Border(
        left=Side(style="thin", color="B8C6C1"),
        right=Side(style="thin", color="B8C6C1"),
        top=Side(style="thin", color="B8C6C1"),
        bottom=Side(style="thin", color="B8C6C1"),
    )
    title_row = sheet.cell(row=1, column=1, value=title)
    if len(headers) > 1:
        sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(headers))
    title_row.font = Font(name="Times New Roman", size=12, bold=True, color="173F35")
    title_row.alignment = Alignment(horizontal="center", vertical="center")
    sheet.row_dimensions[1].height = 26

    for offset, detail in enumerate(details, start=2):
        cell = sheet.cell(row=offset, column=1, value=detail)
        cell.font = Font(name="Times New Roman", size=11)
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        if len(headers) > 1:
            sheet.merge_cells(start_row=offset, start_column=1, end_row=offset, end_column=len(headers))
    header_row = len(details) + 2
    for column, header in enumerate(headers, start=1):
        cell = sheet.cell(row=header_row, column=column, value=header)
        cell.font = Font(name="Times New Roman", size=11, bold=True)
        cell.fill = PatternFill(fill_type="solid", fgColor="E7F1EC")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = thin_border
    sheet.row_dimensions[header_row].height = 30

    for row_index, values in enumerate(rows, start=header_row + 1):
        for column, value in enumerate(values, start=1):
            cell = sheet.cell(row=row_index, column=column, value=value)
            cell.font = Font(name="Times New Roman", size=11)
            cell.alignment = Alignment(
                horizontal="center" if column == 1 or column == len(headers) else "left",
                vertical="center",
                wrap_text=True,
            )
            cell.border = thin_border
        sheet.row_dimensions[row_index].height = 30

    for column in range(1, len(headers) + 1):
        max_width = len(str(headers[column - 1]))
        for row_index in range(header_row + 1, header_row + 1 + len(rows)):
            value = sheet.cell(row=row_index, column=column).value
            max_width = max(max_width, max((len(line) for line in str(value or "").splitlines()), default=0))
        sheet.column_dimensions[sheet.cell(row=header_row, column=column).column_letter].width = min(
            55, max(12, max_width + 3)
        )
    sheet.freeze_panes = f"A{header_row + 1}"
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.page_setup.orientation = "landscape"
    return workbook


def _workbook_response(workbook: Workbook, filename: str) -> StreamingResponse:
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/medicines", response_model=list[MedicineResponse])
def list_medicines(
    search: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Pharmacist", "Accountant")),
):
    query = db.query(Medicine)
    if search and search.strip():
        condition = partial_search_condition(
            search,
            (
                Medicine.brand_name,
                Medicine.generic_name,
                Medicine.active_ingredient,
                Medicine.strength,
                Medicine.dosage_form,
                Medicine.pack_size,
                Medicine.manufacturer,
            ),
        )
        if condition is not None:
            query = query.filter(condition)
        rows = query.order_by(Medicine.brand_name.asc()).offset(offset).limit(limit).all()
        if not rows and offset == 0:
            return fuzzy_medicine_search(db, search.strip(), limit, offset)
        return rows
    return query.order_by(Medicine.brand_name.asc()).offset(offset).limit(limit).all()


@app.get("/api/medicines/count")
def count_medicines(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Pharmacist", "Accountant")),
):
    return {"count": db.query(func.count(Medicine.id)).scalar()}


@app.post(
    "/api/medicines",
    response_model=MedicineResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_medicine(
    payload: MedicineCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Pharmacist")),
):
    values = cleaned_medicine_values(payload.model_dump())
    if not values["brand_name"]:
        raise HTTPException(status_code=422, detail="Medicine name is required")
    dedupe_key = medicine_dedupe_key(values)
    if db.query(Medicine.id).filter(Medicine.dedupe_key == dedupe_key).first():
        raise HTTPException(status_code=409, detail="This medicine already exists in the database")
    medicine = Medicine(**values, dedupe_key=dedupe_key)
    db.add(medicine)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="This medicine already exists in the database") from exc
    db.refresh(medicine)
    return medicine


@app.patch("/api/medicines/{medicine_id}", response_model=MedicineResponse)
def update_medicine(
    medicine_id: uuid.UUID,
    payload: MedicineUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Pharmacist")),
):
    medicine = db.get(Medicine, medicine_id)
    if not medicine:
        raise HTTPException(status_code=404, detail="Medicine not found")
    values = {
        key: value
        for key, value in payload.model_dump(exclude_unset=True).items()
    }
    values = cleaned_medicine_values(values)
    merged = {
        field: values.get(field, getattr(medicine, field))
        for field in (
            "brand_name",
            "generic_name",
            "active_ingredient",
            "strength",
            "dosage_form",
            "pack_size",
            "manufacturer",
        )
    }
    if not merged["brand_name"]:
        raise HTTPException(status_code=422, detail="Medicine name is required")
    dedupe_key = medicine_dedupe_key(merged)
    duplicate = db.query(Medicine.id).filter(
        Medicine.dedupe_key == dedupe_key,
        Medicine.id != medicine.id,
    ).first()
    if duplicate:
        raise HTTPException(status_code=409, detail="Another medicine already has these details")
    for key, value in values.items():
        setattr(medicine, key, value)
    medicine.dedupe_key = dedupe_key
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Another medicine already has these details") from exc
    db.refresh(medicine)
    return medicine


@app.delete("/api/medicines/{medicine_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_medicine(
    medicine_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Pharmacist")),
):
    medicine = db.get(Medicine, medicine_id)
    if not medicine:
        raise HTTPException(status_code=404, detail="Medicine not found")
    order_lines = db.query(PurchaseOrderLine).filter(
        PurchaseOrderLine.medicine_id == medicine.id
    ).count()
    if order_lines:
        raise HTTPException(
            status_code=409,
            detail="This medicine is in a saved purchase order. Remove it from the order before deleting it.",
        )
    db.delete(medicine)
    db.commit()


@app.post("/api/medicines/import/preview")
async def preview_medicine_import(
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Pharmacist")),
):
    if len(files) > 20:
        raise HTTPException(status_code=413, detail="Select no more than 20 files at a time")
    uploads: list[tuple[str, bytes]] = []
    total_bytes = 0
    for file in files:
        filename = file.filename or "unnamed"
        content = await file.read(MAX_FILE_BYTES + 1)
        if len(content) > MAX_FILE_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"{filename} exceeds the 15 MB per-file upload limit",
            )
        total_bytes += len(content)
        if total_bytes > 25 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="The combined upload size exceeds 25 MB")
        uploads.append((filename, content))

    try:
        extraction = extract_medicines(uploads)
    except MedicineFileError as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from exc

    keys = {medicine_dedupe_key(record) for record in extraction.records}
    existing_keys = _existing_medicine_keys(db, keys)
    seen = set(existing_keys)
    records = []
    duplicate_count = 0
    for record in extraction.records:
        key = medicine_dedupe_key(record)
        duplicate = key in seen
        if duplicate:
            duplicate_count += 1
        seen.add(key)
        records.append({**record, "duplicate": duplicate})
    return {
        "records": records,
        "rows_read": len(extraction.records) + extraction.skipped,
        "skipped": extraction.skipped,
        "duplicates": duplicate_count,
        "failed": len(extraction.failures),
        "failures": extraction.failures,
    }


@app.post("/api/medicines/import")
def import_medicine_records(
    payload: MedicineImportRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Pharmacist")),
):
    skipped = 0
    duplicate_count = 0
    failed = 0
    errors = []
    valid_records: list[dict[str, str | None]] = []
    for index, record in enumerate(payload.records, start=1):
        if not str(record.get("brand_name") or "").strip():
            skipped += 1
            continue
        try:
            values = cleaned_medicine_values(MedicineCreate.model_validate(record).model_dump())
        except ValidationError as exc:
            failed += 1
            errors.append({"record": index, "error": exc.errors()[0]["msg"]})
            continue
        valid_records.append(values)

    record_keys = {medicine_dedupe_key(record) for record in valid_records}
    existing_keys = _existing_medicine_keys(db, record_keys)
    seen_keys = set(existing_keys)
    imported = 0
    for values in valid_records:
        key = medicine_dedupe_key(values)
        if key in seen_keys:
            duplicate_count += 1
            continue
        seen_keys.add(key)
        db.add(Medicine(**values, dedupe_key=key))
        imported += 1
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="The medicine database changed during import. Preview the file again and retry.",
        ) from exc
    return {
        "imported": imported,
        "skipped": skipped,
        "duplicates": duplicate_count,
        "failed": failed,
        "errors": errors,
    }


@app.get("/api/medicines/export.xlsx")
def export_medicine_database(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Pharmacist", "Accountant")),
):
    medicines = db.query(Medicine).order_by(Medicine.brand_name.asc()).all()
    rows = [
        [
            medicine.brand_name,
            medicine.generic_name or "",
            medicine.active_ingredient or "",
            medicine.strength or "",
            medicine.dosage_form or "",
            medicine.pack_size or "",
            medicine.manufacturer or "",
        ]
        for medicine in medicines
    ]
    workbook = _make_medicine_workbook(
        "Medicine Database",
        [f"Generated: {datetime.now(BUSINESS_TIMEZONE).strftime('%Y-%m-%d %H:%M %Z')}"],
        [
            "Brand name",
            "Generic name",
            "Active ingredient",
            "Strength",
            "Dosage form",
            "Pack size",
            "Manufacturer",
        ],
        rows,
    )
    return _workbook_response(workbook, "skemtron-medicine-database.xlsx")


def _purchase_order_payload(db: Session, order: PurchaseOrder) -> dict[str, object]:
    lines = (
        db.query(PurchaseOrderLine)
        .filter(PurchaseOrderLine.purchase_order_id == order.id)
        .order_by(PurchaseOrderLine.brand_name.asc())
        .all()
    )
    return {
        "id": order.id,
        "order_number": order.order_number,
        "status": order.status,
        "created_at": order.created_at,
        "updated_at": order.updated_at,
        "total_packs": sum(line.quantity_packs for line in lines),
        "lines": lines,
    }


def _purchase_order_lines(db: Session, payload: PurchaseOrderCreate) -> list[PurchaseOrderLine]:
    quantities: dict[uuid.UUID, int] = {}
    for line in payload.lines:
        quantities[line.medicine_id] = quantities.get(line.medicine_id, 0) + line.quantity_packs
        if quantities[line.medicine_id] > 1_000_000:
            raise HTTPException(status_code=422, detail="Combined medicine quantity is too large")
    medicines = {
        medicine.id: medicine
        for medicine in db.query(Medicine).filter(Medicine.id.in_(quantities)).all()
    }
    if len(medicines) != len(quantities):
        raise HTTPException(status_code=404, detail="One or more selected medicines no longer exist")
    return [
        PurchaseOrderLine(
            medicine_id=medicine_id,
            brand_name=medicines[medicine_id].brand_name,
            generic_name=medicines[medicine_id].generic_name,
            pack_size=medicines[medicine_id].pack_size,
            quantity_packs=quantity,
        )
        for medicine_id, quantity in quantities.items()
    ]


@app.get("/api/purchase-orders", response_model=list[PurchaseOrderResponse])
def list_purchase_orders(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Pharmacist", "Accountant")),
):
    orders = db.query(PurchaseOrder).order_by(PurchaseOrder.updated_at.desc()).limit(500).all()
    return [_purchase_order_payload(db, order) for order in orders]


@app.get("/api/purchase-orders/{order_id}", response_model=PurchaseOrderResponse)
def get_purchase_order(
    order_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Pharmacist", "Accountant")),
):
    order = db.get(PurchaseOrder, order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    return _purchase_order_payload(db, order)


@app.post(
    "/api/purchase-orders",
    response_model=PurchaseOrderResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_purchase_order(
    payload: PurchaseOrderCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Pharmacist", "Accountant")),
):
    order = PurchaseOrder(
        order_number=f"PO-{datetime.now(BUSINESS_TIMEZONE):%Y%m%d}-{uuid.uuid4().hex[:8].upper()}",
        status="draft",
    )
    db.add(order)
    db.flush()
    lines = _purchase_order_lines(db, payload)
    for line in lines:
        line.purchase_order_id = order.id
    db.add_all(lines)
    db.commit()
    db.refresh(order)
    return _purchase_order_payload(db, order)


@app.put("/api/purchase-orders/{order_id}", response_model=PurchaseOrderResponse)
def update_purchase_order(
    order_id: uuid.UUID,
    payload: PurchaseOrderCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Pharmacist", "Accountant")),
):
    order = db.get(PurchaseOrder, order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    if order.status != "draft":
        raise HTTPException(status_code=409, detail="Only draft purchase orders can be changed")
    new_lines = _purchase_order_lines(db, payload)
    db.query(PurchaseOrderLine).filter(
        PurchaseOrderLine.purchase_order_id == order.id
    ).delete(synchronize_session=False)
    order.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.add_all(
        [
            PurchaseOrderLine(
                purchase_order_id=order.id,
                medicine_id=line.medicine_id,
                brand_name=line.brand_name,
                generic_name=line.generic_name,
                pack_size=line.pack_size,
                quantity_packs=line.quantity_packs,
            )
            for line in new_lines
        ]
    )
    db.commit()
    db.refresh(order)
    return _purchase_order_payload(db, order)


@app.delete("/api/purchase-orders/{order_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_purchase_order(
    order_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Pharmacist", "Accountant")),
):
    order = db.get(PurchaseOrder, order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    db.query(PurchaseOrderLine).filter(
        PurchaseOrderLine.purchase_order_id == order.id
    ).delete(synchronize_session=False)
    db.delete(order)
    db.commit()


@app.get("/api/purchase-orders/{order_id}/export.xlsx")
def export_purchase_order(
    order_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Pharmacist", "Accountant")),
):
    order = db.get(PurchaseOrder, order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Purchase order not found")
    lines = (
        db.query(PurchaseOrderLine)
        .filter(PurchaseOrderLine.purchase_order_id == order.id)
        .order_by(PurchaseOrderLine.brand_name.asc())
        .all()
    )
    rows = [
        [
            serial,
            line.brand_name,
            line.generic_name or "",
            line.pack_size or "",
            line.quantity_packs,
        ]
        for serial, line in enumerate(lines, start=1)
    ]
    total_packs = sum(line.quantity_packs for line in lines)
    rows.append(["", "", "", "Total packs", total_packs])
    workbook = _make_medicine_workbook(
        "Purchase Order",
        [
            f"Purchase order number: {order.order_number}",
            f"Generated: {datetime.now(BUSINESS_TIMEZONE).strftime('%Y-%m-%d %H:%M %Z')}",
        ],
        ["S/N", "Medicine name", "Generic name", "Pack size", "Number of packs"],
        rows,
    )
    filename = f"purchase-order-{order.order_number}.xlsx"
    return _workbook_response(workbook, filename)


@app.post("/api/sales", response_model=SaleResponse, status_code=status.HTTP_201_CREATED)
def create_sale(
    payload: SaleCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Cashier", "Manager")),
):
    if payload.patient_id is not None and not db.get(Patient, payload.patient_id):
        raise HTTPException(status_code=404, detail="Patient not found")
    if payload.payment_method == "credit":
        if payload.patient_id is None:
            raise HTTPException(status_code=422, detail="Select a registered patient for a credit sale")
        if payload.currency.upper() != "SAR":
            raise HTTPException(status_code=422, detail="Patient credit sales must use SAR")
        if payload.amount_paid_minor != 0:
            raise HTTPException(
                status_code=422,
                detail="Record credit sale payments in the Patient Credit Management payment section",
            )

    if db.query(Sale).filter(Sale.receipt_number == payload.receipt_number.strip()).first():
        raise HTTPException(status_code=409, detail="This receipt number already exists")

    subtotal_minor = sum(line.quantity * line.unit_price_minor for line in payload.lines)
    tax_minor = sum(line.tax_minor for line in payload.lines)
    total_minor = subtotal_minor + tax_minor

    if payload.payment_method != "credit" and payload.amount_paid_minor < total_minor:
        raise HTTPException(
            status_code=422,
            detail="Amount paid is less than the total sale amount",
        )

    change_minor = max(payload.amount_paid_minor - total_minor, 0)
    sale = Sale(
        patient_id=payload.patient_id,
        receipt_number=payload.receipt_number.strip(),
        currency=payload.currency.upper(),
        payment_method=payload.payment_method,
        subtotal_minor=subtotal_minor,
        tax_minor=tax_minor,
        total_minor=total_minor,
        amount_paid_minor=payload.amount_paid_minor,
        change_minor=change_minor,
        status="posted",
        posted_at=datetime.now(timezone.utc),
    )
    db.add(sale)
    db.flush()

    sale_lines = []
    for line in payload.lines:
        sale_line = SaleLine(
            sale_id=sale.id,
            description=line.description.strip(),
            quantity=line.quantity,
            unit_price_minor=line.unit_price_minor,
            tax_minor=line.tax_minor,
            line_total_minor=(line.quantity * line.unit_price_minor) + line.tax_minor,
        )
        sale_lines.append(sale_line)
        db.add(sale_line)

    if payload.payment_method == "credit":
        if total_minor <= 0:
            raise HTTPException(status_code=422, detail="A patient credit sale must have a positive total")
        db.flush()
        now = datetime.now(timezone.utc)
        transaction_number = f"PCS-POS-{sale.id.hex[:16].upper()}"
        credit_transaction = PatientCreditTransaction(
            transaction_number=transaction_number,
            idempotency_key=f"pos-sale-{sale.id}",
            request_hash=patient_credit_request_hash(payload.model_dump(mode="json")),
            patient_id=sale.patient_id,
            sale_id=sale.id,
            total_minor=total_minor,
            outstanding_minor=total_minor,
            currency="SAR",
            created_by=user.id if user else None,
            created_at=now,
        )
        db.add(credit_transaction)
        db.flush()
        for sale_line in sale_lines:
            db.add(
                PatientCreditItem(
                    credit_transaction_id=credit_transaction.id,
                    sale_line_id=sale_line.id,
                    medicine_id=None,
                    description=sale_line.description,
                    quantity=sale_line.quantity,
                    unit_price_minor=sale_line.unit_price_minor,
                    line_total_minor=sale_line.line_total_minor,
                )
            )
        db.add(
            PatientCreditLedgerEntry(
                entry_number=f"PCL-{uuid.uuid4().hex[:16].upper()}",
                patient_id=sale.patient_id,
                credit_transaction_id=credit_transaction.id,
                entry_type="credit_sale",
                description=f"POS credit sale {transaction_number}",
                debit_minor=total_minor,
                credit_minor=0,
                created_by=user.id if user else None,
                created_at=now,
            )
        )
        accounts_receivable = patient_credit_account(
            db, "PATIENT-AR", "Patient Accounts Receivable", "asset"
        )
        credit_sales = patient_credit_account(
            db, "PATIENT-CREDIT-SALES", "Patient Credit Sales", "revenue"
        )
        post_patient_credit_journal(
            db,
            f"PCJ-{uuid.uuid4().hex[:16].upper()}",
            f"Patient POS credit sale {transaction_number}",
            now.astimezone(BUSINESS_TIMEZONE).date(),
            accounts_receivable,
            credit_sales,
            total_minor,
            user.id if user else None,
        )

    db.commit()
    db.refresh(sale)
    return sale


@app.get("/api/sales", response_model=list[SaleResponse])
def list_sales(
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    return db.query(Sale).order_by(Sale.posted_at.desc()).limit(limit).all()


def patient_credit_status(transaction: PatientCreditTransaction, paid_minor: int) -> str:
    if transaction.outstanding_minor == 0:
        return "paid"
    if paid_minor == 0 and transaction.outstanding_minor >= transaction.total_minor:
        return "unpaid"
    return "partially_paid"


def patient_credit_transaction_response(
    db: Session,
    transaction: PatientCreditTransaction,
) -> dict:
    patient = db.get(Patient, transaction.patient_id)
    items = (
        db.query(PatientCreditItem)
        .filter(PatientCreditItem.credit_transaction_id == transaction.id)
        .order_by(PatientCreditItem.id.asc())
        .all()
    )
    paid_minor = (
        db.query(func.coalesce(func.sum(PatientCreditAllocation.amount_minor), 0))
        .filter(PatientCreditAllocation.credit_transaction_id == transaction.id)
        .scalar()
    )
    payments = (
        db.query(PatientCreditPayment, PatientCreditAllocation.amount_minor)
        .join(
            PatientCreditAllocation,
            PatientCreditAllocation.payment_id == PatientCreditPayment.id,
        )
        .filter(PatientCreditAllocation.credit_transaction_id == transaction.id)
        .order_by(PatientCreditPayment.payment_date.asc(), PatientCreditPayment.created_at.asc())
        .all()
    )
    return {
        "id": str(transaction.id),
        "transaction_number": transaction.transaction_number,
        "patient_id": str(transaction.patient_id),
        "patient_name": patient.full_name if patient else "Unknown patient",
        "patient_code": patient.code if patient else "",
        "patient_phone": patient.phone if patient else None,
        "sale_id": str(transaction.sale_id),
        "created_at": transaction.created_at.isoformat(),
        "currency": transaction.currency,
        "total_minor": transaction.total_minor,
        "paid_minor": paid_minor,
        "outstanding_minor": transaction.outstanding_minor,
        "status": patient_credit_status(transaction, paid_minor),
        "products": [
            {
                "id": str(item.id),
                "medicine_id": str(item.medicine_id) if item.medicine_id else None,
                "description": item.description,
                "quantity": item.quantity,
                "unit_price_minor": item.unit_price_minor,
                "line_total_minor": item.line_total_minor,
            }
            for item in items
        ],
        "payments": [
            {
                "id": str(payment.id),
                "payment_number": payment.payment_number,
                "payment_date": payment.payment_date.isoformat(),
                "amount_minor": amount_minor,
                "payment_method": payment.payment_method,
                "reference": payment.reference,
                "notes": payment.notes,
            }
            for payment, amount_minor in payments
        ],
    }


def patient_credit_transactions_response(
    db: Session,
    transactions: list[PatientCreditTransaction],
) -> list[dict]:
    if not transactions:
        return []
    transaction_ids = [transaction.id for transaction in transactions]
    patient_ids = {transaction.patient_id for transaction in transactions}
    patients = {
        patient.id: patient
        for patient in db.query(Patient).filter(Patient.id.in_(patient_ids)).all()
    }
    products: dict[uuid.UUID, list[PatientCreditItem]] = {}
    for item in (
        db.query(PatientCreditItem)
        .filter(PatientCreditItem.credit_transaction_id.in_(transaction_ids))
        .order_by(PatientCreditItem.id.asc())
        .all()
    ):
        products.setdefault(item.credit_transaction_id, []).append(item)
    paid = dict(
        db.query(
            PatientCreditAllocation.credit_transaction_id,
            func.sum(PatientCreditAllocation.amount_minor),
        )
        .filter(PatientCreditAllocation.credit_transaction_id.in_(transaction_ids))
        .group_by(PatientCreditAllocation.credit_transaction_id)
        .all()
    )
    payment_rows = (
        db.query(
            PatientCreditAllocation.credit_transaction_id,
            PatientCreditPayment,
            PatientCreditAllocation.amount_minor,
        )
        .join(
            PatientCreditPayment,
            PatientCreditPayment.id == PatientCreditAllocation.payment_id,
        )
        .filter(PatientCreditAllocation.credit_transaction_id.in_(transaction_ids))
        .order_by(
            PatientCreditPayment.payment_date.asc(),
            PatientCreditPayment.created_at.asc(),
        )
        .all()
    )
    payments: dict[uuid.UUID, list[tuple[PatientCreditPayment, int]]] = {}
    for transaction_id, payment, amount_minor in payment_rows:
        payments.setdefault(transaction_id, []).append((payment, amount_minor))

    responses = []
    for transaction in transactions:
        patient = patients.get(transaction.patient_id)
        paid_minor = paid.get(transaction.id, 0)
        responses.append(
            {
                "id": str(transaction.id),
                "transaction_number": transaction.transaction_number,
                "patient_id": str(transaction.patient_id),
                "patient_name": patient.full_name if patient else "Unknown patient",
                "patient_code": patient.code if patient else "",
                "patient_phone": patient.phone if patient else None,
                "sale_id": str(transaction.sale_id),
                "created_at": transaction.created_at.isoformat(),
                "currency": transaction.currency,
                "total_minor": transaction.total_minor,
                "paid_minor": paid_minor,
                "outstanding_minor": transaction.outstanding_minor,
                "status": patient_credit_status(transaction, paid_minor),
                "products": [
                    {
                        "id": str(item.id),
                        "medicine_id": str(item.medicine_id) if item.medicine_id else None,
                        "description": item.description,
                        "quantity": item.quantity,
                        "unit_price_minor": item.unit_price_minor,
                        "line_total_minor": item.line_total_minor,
                    }
                    for item in products.get(transaction.id, [])
                ],
                "payments": [
                    {
                        "id": str(payment.id),
                        "payment_number": payment.payment_number,
                        "payment_date": payment.payment_date.isoformat(),
                        "amount_minor": amount_minor,
                        "payment_method": payment.payment_method,
                        "reference": payment.reference,
                        "notes": payment.notes,
                    }
                    for payment, amount_minor in payments.get(transaction.id, [])
                ],
            }
        )
    return responses


def patient_credit_request_hash(payload: object) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def patient_credit_account(
    db: Session,
    code: str,
    name: str,
    account_type: str,
) -> Account:
    account = db.query(Account).filter(Account.code == code).first()
    if account:
        if account.account_type != account_type or not account.is_active:
            raise HTTPException(
                status_code=409,
                detail=f"Accounting account {code} must be active and have type {account_type}",
            )
        return account
    account = Account(
        code=code,
        name=name,
        account_type=account_type,
        is_active=True,
    )
    db.add(account)
    db.flush()
    return account


def post_patient_credit_journal(
    db: Session,
    entry_number: str,
    description: str,
    entry_date: date,
    debit_account: Account,
    credit_account: Account,
    amount_minor: int,
    actor_id: uuid.UUID | None,
) -> None:
    entry = JournalEntry(
        entry_number=entry_number,
        description=description,
        entry_date=entry_date,
        status="posted",
        posted_at=datetime.now(timezone.utc),
    )
    db.add(entry)
    db.flush()
    db.add_all(
        [
            JournalLine(
                journal_entry_id=entry.id,
                account_id=debit_account.id,
                debit_minor=amount_minor,
                credit_minor=0,
            ),
            JournalLine(
                journal_entry_id=entry.id,
                account_id=credit_account.id,
                debit_minor=0,
                credit_minor=amount_minor,
            ),
        ]
    )


def create_patient_credit_sale(
    payload: PatientCreditSaleCreate,
    db: Session,
    user: User | None,
) -> PatientCreditTransaction:
    request_hash = patient_credit_request_hash(payload.model_dump(mode="json"))
    idempotency_key = payload.idempotency_key.strip()
    existing = (
        db.query(PatientCreditTransaction)
        .filter(PatientCreditTransaction.idempotency_key == idempotency_key)
        .first()
    )
    if existing:
        if existing.request_hash != request_hash:
            raise HTTPException(status_code=409, detail="This credit sale key was already used with different details")
        return existing

    patient = db.get(Patient, payload.patient_id)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")

    medicine_ids = {line.medicine_id for line in payload.lines}
    medicines = {
        medicine.id: medicine
        for medicine in db.query(Medicine).filter(Medicine.id.in_(medicine_ids)).all()
    }
    if len(medicines) != len(medicine_ids):
        raise HTTPException(status_code=404, detail="One or more selected medicines are no longer available")

    calculated_lines = []
    total_minor = 0
    for line in payload.lines:
        line_total_minor = line.quantity * line.unit_price_minor
        if line_total_minor > 2_000_000_000:
            raise HTTPException(status_code=422, detail="A credit sale line exceeds the supported amount")
        total_minor += line_total_minor
        calculated_lines.append((line, medicines[line.medicine_id], line_total_minor))
    if total_minor <= 0 or total_minor > 2_000_000_000:
        raise HTTPException(status_code=422, detail="Credit sale total must be between SAR 0.01 and SAR 20,000,000")

    now = datetime.now(timezone.utc)
    transaction_number = f"PCS-{now.astimezone(BUSINESS_TIMEZONE):%Y%m%d}-{uuid.uuid4().hex[:10].upper()}"
    sale = Sale(
        patient_id=patient.id,
        receipt_number=transaction_number,
        currency="SAR",
        payment_method="credit",
        subtotal_minor=total_minor,
        tax_minor=0,
        total_minor=total_minor,
        amount_paid_minor=0,
        change_minor=0,
        status="posted",
        posted_at=now,
    )
    db.add(sale)
    db.flush()

    transaction = PatientCreditTransaction(
        transaction_number=transaction_number,
        idempotency_key=idempotency_key,
        request_hash=request_hash,
        patient_id=patient.id,
        sale_id=sale.id,
        total_minor=total_minor,
        outstanding_minor=total_minor,
        currency="SAR",
        created_by=user.id if user else None,
        created_at=now,
    )
    db.add(transaction)
    db.flush()

    for line, medicine, line_total_minor in calculated_lines:
        sale_line = SaleLine(
            sale_id=sale.id,
            description=" ".join(
                value for value in (medicine.brand_name, medicine.strength, medicine.dosage_form) if value
            ),
            quantity=line.quantity,
            unit_price_minor=line.unit_price_minor,
            tax_minor=0,
            line_total_minor=line_total_minor,
        )
        db.add(sale_line)
        db.flush()
        db.add(
            PatientCreditItem(
                credit_transaction_id=transaction.id,
                sale_line_id=sale_line.id,
                medicine_id=medicine.id,
                description=sale_line.description,
                quantity=line.quantity,
                unit_price_minor=line.unit_price_minor,
                line_total_minor=line_total_minor,
            )
        )

    db.add(
        PatientCreditLedgerEntry(
            entry_number=f"PCL-{uuid.uuid4().hex[:16].upper()}",
            patient_id=patient.id,
            credit_transaction_id=transaction.id,
            entry_type="credit_sale",
            description=f"Credit sale {transaction_number}",
            debit_minor=total_minor,
            credit_minor=0,
            created_by=user.id if user else None,
            created_at=now,
        )
    )
    accounts_receivable = patient_credit_account(db, "PATIENT-AR", "Patient Accounts Receivable", "asset")
    credit_sales = patient_credit_account(db, "PATIENT-CREDIT-SALES", "Patient Credit Sales", "revenue")
    post_patient_credit_journal(
        db,
        f"PCJ-{uuid.uuid4().hex[:16].upper()}",
        f"Patient credit sale {transaction_number}",
        now.astimezone(BUSINESS_TIMEZONE).date(),
        accounts_receivable,
        credit_sales,
        total_minor,
        user.id if user else None,
    )
    return transaction


@app.get("/api/credit/summary")
def patient_credit_summary(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Cashier", "Manager", "Pharmacist", "Accountant")),
):
    total_sales = db.query(func.coalesce(func.sum(PatientCreditTransaction.total_minor), 0)).scalar()
    total_paid = db.query(func.coalesce(func.sum(PatientCreditPayment.amount_minor), 0)).scalar()
    total_outstanding = db.query(func.coalesce(func.sum(PatientCreditTransaction.outstanding_minor), 0)).scalar()
    patient_count = (
        db.query(func.count(func.distinct(PatientCreditTransaction.patient_id)))
        .filter(PatientCreditTransaction.outstanding_minor > 0)
        .scalar()
    )
    return {
        "total_credit_sales_minor": total_sales,
        "total_payments_received_minor": total_paid,
        "total_outstanding_minor": total_outstanding,
        "patients_with_outstanding": patient_count,
        "currency": "SAR",
    }


@app.get("/api/credit/patients")
def search_patient_credit_patients(
    search: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=30, ge=1, le=100),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Cashier", "Manager", "Pharmacist", "Accountant")),
):
    query = db.query(Patient)
    if search and search.strip():
        condition = partial_search_condition(
            search, (Patient.full_name, Patient.code), (Patient.phone,)
        )
        if condition is not None:
            query = query.filter(condition)
    patients = query.order_by(Patient.full_name.asc()).limit(limit).all()
    if not patients:
        return []
    totals = {
        patient_id: (total_minor, outstanding_minor)
        for patient_id, total_minor, outstanding_minor in db.query(
            PatientCreditTransaction.patient_id,
            func.coalesce(func.sum(PatientCreditTransaction.total_minor), 0),
            func.coalesce(func.sum(PatientCreditTransaction.outstanding_minor), 0),
        )
        .filter(PatientCreditTransaction.patient_id.in_([patient.id for patient in patients]))
        .group_by(PatientCreditTransaction.patient_id)
        .all()
    }
    payments = dict(
        db.query(
            PatientCreditPayment.patient_id,
            func.coalesce(func.sum(PatientCreditPayment.amount_minor), 0),
        )
        .filter(PatientCreditPayment.patient_id.in_([patient.id for patient in patients]))
        .group_by(PatientCreditPayment.patient_id)
        .all()
    )
    return [
        {
            "id": str(patient.id),
            "code": patient.code,
            "full_name": patient.full_name,
            "phone": patient.phone,
            "total_credit_minor": totals.get(patient.id, (0, 0))[0],
            "outstanding_minor": totals.get(patient.id, (0, 0))[1],
            "paid_minor": payments.get(patient.id, 0),
        }
        for patient in patients
    ]


@app.get("/api/credit/patients/{patient_id}")
def get_patient_credit_history(
    patient_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Cashier", "Manager", "Pharmacist", "Accountant")),
):
    patient = db.get(Patient, patient_id)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")
    transactions = (
        db.query(PatientCreditTransaction)
        .filter(PatientCreditTransaction.patient_id == patient.id)
        .order_by(PatientCreditTransaction.created_at.desc())
        .limit(500)
        .all()
    )
    total_credit = (
        db.query(func.coalesce(func.sum(PatientCreditTransaction.total_minor), 0))
        .filter(PatientCreditTransaction.patient_id == patient.id)
        .scalar()
    )
    total_outstanding = (
        db.query(func.coalesce(func.sum(PatientCreditTransaction.outstanding_minor), 0))
        .filter(PatientCreditTransaction.patient_id == patient.id)
        .scalar()
    )
    total_paid = (
        db.query(func.coalesce(func.sum(PatientCreditPayment.amount_minor), 0))
        .filter(PatientCreditPayment.patient_id == patient.id)
        .scalar()
    )
    return {
        "patient": {
            "id": str(patient.id),
            "code": patient.code,
            "full_name": patient.full_name,
            "phone": patient.phone,
        },
        "total_credit_minor": total_credit,
        "total_paid_minor": total_paid,
        "outstanding_minor": total_outstanding,
        "transactions": patient_credit_transactions_response(db, transactions),
    }


@app.post("/api/credit/sales", status_code=status.HTTP_201_CREATED)
def post_patient_credit_sale(
    payload: PatientCreditSaleCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Cashier", "Manager", "Pharmacist")),
):
    try:
        transaction = create_patient_credit_sale(payload, db, user)
        db.commit()
        db.refresh(transaction)
        return patient_credit_transaction_response(db, transaction)
    except IntegrityError as exc:
        db.rollback()
        existing = (
            db.query(PatientCreditTransaction)
            .filter(PatientCreditTransaction.idempotency_key == payload.idempotency_key.strip())
            .first()
        )
        request_hash = patient_credit_request_hash(payload.model_dump(mode="json"))
        if existing and existing.request_hash == request_hash:
            return patient_credit_transaction_response(db, existing)
        raise HTTPException(status_code=409, detail="Credit sale could not be saved because a record already exists") from exc


@app.get("/api/credit/sales")
def list_patient_credit_sales(
    search: str | None = Query(default=None, max_length=200),
    status_filter: str | None = Query(default=None, alias="status", pattern="^(unpaid|partially_paid|paid)$"),
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Cashier", "Manager", "Pharmacist", "Accountant")),
):
    query = (
        db.query(PatientCreditTransaction)
        .join(Patient, Patient.id == PatientCreditTransaction.patient_id)
    )
    if search and search.strip():
        patient_condition = partial_search_condition(
            search, (Patient.full_name, Patient.code), (Patient.phone,)
        )
        transaction_condition = partial_search_condition(
            search, (PatientCreditTransaction.transaction_number,)
        )
        item_condition = partial_search_condition(search, (PatientCreditItem.description,))
        matching_transactions = (
            db.query(PatientCreditItem.credit_transaction_id)
            .filter(item_condition)
        )
        query = query.filter(
            or_(
                patient_condition,
                transaction_condition,
                PatientCreditTransaction.id.in_(matching_transactions),
            )
        )
    if date_from:
        query = query.filter(
            PatientCreditTransaction.created_at >= datetime.combine(date_from, time.min)
        )
    if date_to:
        query = query.filter(
            PatientCreditTransaction.created_at < datetime.combine(date_to + timedelta(days=1), time.min)
        )
    if status_filter == "paid":
        query = query.filter(PatientCreditTransaction.outstanding_minor == 0)
    elif status_filter == "unpaid":
        query = query.filter(PatientCreditTransaction.outstanding_minor == PatientCreditTransaction.total_minor)
    elif status_filter == "partially_paid":
        query = query.filter(
            PatientCreditTransaction.outstanding_minor > 0,
            PatientCreditTransaction.outstanding_minor != PatientCreditTransaction.total_minor,
        )

    total = query.count()
    transactions = (
        query.order_by(PatientCreditTransaction.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return {
        "total": total,
        "items": patient_credit_transactions_response(db, transactions),
    }


@app.get("/api/credit/sales/export.xlsx")
def export_patient_credit_sales(
    search: str | None = Query(default=None, max_length=200),
    status_filter: str | None = Query(default=None, alias="status", pattern="^(unpaid|partially_paid|paid)$"),
    date_from: date | None = None,
    date_to: date | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Pharmacist", "Accountant")),
):
    result = list_patient_credit_sales(search, status_filter, date_from, date_to, 500, 0, db, user)
    items = list(result["items"])
    for offset in range(500, result["total"], 500):
        batch = list_patient_credit_sales(
            search, status_filter, date_from, date_to, 500, offset, db, user
        )
        items.extend(batch["items"])
    rows = []
    for item in items:
        rows.append(
            [
                item["transaction_number"],
                item["created_at"],
                item["patient_name"],
                item["patient_phone"] or "",
                ", ".join(product["description"] for product in item["products"]),
                item["total_minor"] / 100,
                item["paid_minor"] / 100,
                item["outstanding_minor"] / 100,
                item["status"].replace("_", " ").upper(),
            ]
        )
    workbook = _make_medicine_workbook(
        "Patient Credit Sales",
        ["Currency: SAR", f"Matching records: {result['total']}"],
        [
            "Transaction ID", "Date", "Patient", "Mobile", "Products",
            "Total credit (SAR)", "Paid (SAR)", "Outstanding (SAR)", "Status",
        ],
        rows,
    )
    return _workbook_response(workbook, "skemtron-patient-credit-sales.xlsx")


@app.get("/api/credit/sales/{credit_transaction_id}")
def get_patient_credit_sale(
    credit_transaction_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Cashier", "Manager", "Pharmacist", "Accountant")),
):
    transaction = db.get(PatientCreditTransaction, credit_transaction_id)
    if not transaction:
        raise HTTPException(status_code=404, detail="Credit sale not found")
    return patient_credit_transaction_response(db, transaction)


@app.post("/api/credit/payments", status_code=status.HTTP_201_CREATED)
def process_patient_credit_payment(
    payload: PatientCreditPaymentCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Cashier", "Manager", "Pharmacist")),
):
    request_hash = patient_credit_request_hash(payload.model_dump(mode="json"))
    idempotency_key = payload.idempotency_key.strip()
    existing = (
        db.query(PatientCreditPayment)
        .filter(PatientCreditPayment.idempotency_key == idempotency_key)
        .first()
    )
    if existing:
        if existing.request_hash != request_hash:
            raise HTTPException(status_code=409, detail="This payment key was already used with different details")
        return patient_credit_payment_response(db, existing)

    patient = db.get(Patient, payload.patient_id)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")
    transactions_query = db.query(PatientCreditTransaction).filter(
        PatientCreditTransaction.patient_id == patient.id,
        PatientCreditTransaction.outstanding_minor > 0,
    )
    if payload.credit_transaction_id:
        transactions_query = transactions_query.filter(
            PatientCreditTransaction.id == payload.credit_transaction_id
        )
    transactions = transactions_query.order_by(
        PatientCreditTransaction.created_at.asc(),
        PatientCreditTransaction.id.asc(),
    ).all()
    if not transactions:
        raise HTTPException(status_code=404, detail="No outstanding credit sale was found for this patient")
    available_minor = sum(transaction.outstanding_minor for transaction in transactions)
    if payload.amount_minor > available_minor:
        raise HTTPException(status_code=422, detail="Payment cannot exceed the outstanding balance")
    if payload.credit_transaction_id and payload.amount_minor > transactions[0].outstanding_minor:
        raise HTTPException(status_code=422, detail="Payment cannot exceed the selected transaction balance")

    now = datetime.now(timezone.utc)
    payment_number = f"PCP-{now.astimezone(BUSINESS_TIMEZONE):%Y%m%d}-{uuid.uuid4().hex[:10].upper()}"
    payment = PatientCreditPayment(
        payment_number=payment_number,
        idempotency_key=idempotency_key,
        request_hash=request_hash,
        patient_id=patient.id,
        amount_minor=payload.amount_minor,
        outstanding_after_minor=available_minor - payload.amount_minor,
        payment_date=payload.payment_date,
        payment_method=payload.payment_method,
        reference=payload.reference.strip() if payload.reference else None,
        notes=payload.notes.strip() if payload.notes else None,
        created_by=user.id if user else None,
        created_at=now,
    )
    db.add(payment)
    db.flush()

    remaining_minor = payload.amount_minor
    for transaction in transactions:
        if remaining_minor == 0:
            break
        allocation_minor = min(transaction.outstanding_minor, remaining_minor)
        result = db.execute(
            update(PatientCreditTransaction)
            .where(
                PatientCreditTransaction.id == transaction.id,
                PatientCreditTransaction.patient_id == patient.id,
                PatientCreditTransaction.outstanding_minor >= allocation_minor,
            )
            .values(outstanding_minor=PatientCreditTransaction.outstanding_minor - allocation_minor)
        )
        if result.rowcount != 1:
            db.rollback()
            raise HTTPException(status_code=409, detail="Outstanding balance changed; refresh and retry the payment")
        db.add(
            PatientCreditAllocation(
                payment_id=payment.id,
                credit_transaction_id=transaction.id,
                amount_minor=allocation_minor,
            )
        )
        remaining_minor -= allocation_minor
    if remaining_minor:
        db.rollback()
        raise HTTPException(status_code=409, detail="Payment could not be fully allocated; refresh and retry")
    payment.outstanding_after_minor = (
        db.query(func.coalesce(func.sum(PatientCreditTransaction.outstanding_minor), 0))
        .filter(PatientCreditTransaction.patient_id == patient.id)
        .scalar()
    )

    db.add(
        PatientCreditLedgerEntry(
            entry_number=f"PCL-{uuid.uuid4().hex[:16].upper()}",
            patient_id=patient.id,
            payment_id=payment.id,
            entry_type="credit_payment",
            description=f"Credit payment {payment_number}",
            debit_minor=0,
            credit_minor=payment.amount_minor,
            payment_method=payment.payment_method,
            created_by=user.id if user else None,
            created_at=now,
        )
    )
    accounts_receivable = patient_credit_account(db, "PATIENT-AR", "Patient Accounts Receivable", "asset")
    payment_account_config = {
        "cash": ("PATIENT-CREDIT-CASH", "Patient Credit Cash", "asset"),
        "card": ("PATIENT-CREDIT-CARD", "Patient Credit Card Receipts", "asset"),
        "bank_transfer": ("PATIENT-CREDIT-BANK", "Patient Credit Bank Receipts", "asset"),
        "other": ("PATIENT-CREDIT-OTHER", "Other Patient Credit Receipts", "asset"),
    }
    code, name, account_type = payment_account_config[payment.payment_method]
    payment_account = patient_credit_account(db, code, name, account_type)
    post_patient_credit_journal(
        db,
        f"PCJ-{uuid.uuid4().hex[:16].upper()}",
        f"Patient credit payment {payment_number}",
        payment.payment_date,
        payment_account,
        accounts_receivable,
        payment.amount_minor,
        user.id if user else None,
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        existing = (
            db.query(PatientCreditPayment)
            .filter(PatientCreditPayment.idempotency_key == idempotency_key)
            .first()
        )
        if existing and existing.request_hash == request_hash:
            return patient_credit_payment_response(db, existing)
        raise HTTPException(status_code=409, detail="Payment could not be saved because a record already exists") from exc
    db.refresh(payment)
    return patient_credit_payment_response(db, payment)


def patient_credit_payment_response(db: Session, payment: PatientCreditPayment) -> dict:
    allocations = (
        db.query(
            PatientCreditAllocation,
            PatientCreditTransaction.transaction_number,
            PatientCreditTransaction.created_at,
        )
        .join(
            PatientCreditTransaction,
            PatientCreditTransaction.id == PatientCreditAllocation.credit_transaction_id,
        )
        .filter(PatientCreditAllocation.payment_id == payment.id)
        .order_by(PatientCreditTransaction.created_at.asc(), PatientCreditTransaction.id.asc())
        .all()
    )
    patient = db.get(Patient, payment.patient_id)
    return {
        "id": str(payment.id),
        "payment_number": payment.payment_number,
        "patient_id": str(payment.patient_id),
        "patient_name": patient.full_name if patient else "Unknown patient",
        "patient_code": patient.code if patient else "",
        "patient_phone": patient.phone if patient else None,
        "amount_minor": payment.amount_minor,
        "payment_date": payment.payment_date.isoformat(),
        "payment_method": payment.payment_method,
        "reference": payment.reference,
        "notes": payment.notes,
        "created_at": payment.created_at.isoformat(),
        "allocations": [
            {
                "transaction_number": transaction_number,
                "amount_minor": allocation.amount_minor,
            }
            for allocation, transaction_number, _created_at in allocations
        ],
        "outstanding_minor": payment.outstanding_after_minor,
    }


@app.get("/api/credit/payments/{payment_id}")
def get_patient_credit_payment(
    payment_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Cashier", "Manager", "Pharmacist", "Accountant")),
):
    payment = db.get(PatientCreditPayment, payment_id)
    if not payment:
        raise HTTPException(status_code=404, detail="Credit payment not found")
    return patient_credit_payment_response(db, payment)


@app.post("/api/credit/adjustments", status_code=status.HTTP_201_CREATED)
def adjust_patient_credit_balance(
    payload: PatientCreditAdjustmentCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Accountant")),
):
    transaction = db.get(PatientCreditTransaction, payload.credit_transaction_id)
    if not transaction:
        raise HTTPException(status_code=404, detail="Credit sale not found")
    if payload.direction == "decrease" and payload.amount_minor > transaction.outstanding_minor:
        raise HTTPException(status_code=422, detail="Adjustment cannot reduce the balance below zero")
    difference = (
        payload.amount_minor if payload.direction == "increase" else -payload.amount_minor
    )
    adjustment_query = update(PatientCreditTransaction).where(
        PatientCreditTransaction.id == transaction.id,
    )
    if payload.direction == "decrease":
        adjustment_query = adjustment_query.where(
            PatientCreditTransaction.outstanding_minor >= payload.amount_minor
        )
    elif transaction.outstanding_minor + payload.amount_minor > 2_000_000_000:
        raise HTTPException(status_code=422, detail="Adjusted balance exceeds the supported amount")
    result = db.execute(
        adjustment_query.values(
            outstanding_minor=PatientCreditTransaction.outstanding_minor + difference
        )
    )
    if result.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="Outstanding balance changed; refresh and retry the adjustment")

    now = datetime.now(timezone.utc)
    adjustment_number = f"PCA-{now.astimezone(BUSINESS_TIMEZONE):%Y%m%d}-{uuid.uuid4().hex[:10].upper()}"
    increase = payload.direction == "increase"
    debit_account = patient_credit_account(
        db,
        "PATIENT-AR" if increase else "PATIENT-CREDIT-ADJUSTMENT-EXPENSE",
        "Patient Accounts Receivable" if increase else "Patient Credit Adjustment Expense",
        "asset" if increase else "expense",
    )
    credit_account = patient_credit_account(
        db,
        "PATIENT-CREDIT-ADJUSTMENT-REVENUE" if increase else "PATIENT-AR",
        "Patient Credit Adjustment Revenue" if increase else "Patient Accounts Receivable",
        "revenue" if increase else "asset",
    )
    db.add(
        PatientCreditLedgerEntry(
            entry_number=f"PCL-{uuid.uuid4().hex[:16].upper()}",
            patient_id=transaction.patient_id,
            credit_transaction_id=transaction.id,
            entry_type="credit_adjustment",
            description=payload.reason.strip(),
            debit_minor=payload.amount_minor if increase else 0,
            credit_minor=0 if increase else payload.amount_minor,
            created_by=user.id if user else None,
            created_at=now,
        )
    )
    post_patient_credit_journal(
        db,
        f"PCJ-{uuid.uuid4().hex[:16].upper()}",
        f"Patient credit adjustment {adjustment_number}: {payload.reason.strip()}",
        now.astimezone(BUSINESS_TIMEZONE).date(),
        debit_account,
        credit_account,
        payload.amount_minor,
        user.id if user else None,
    )
    db.commit()
    return {
        "adjustment_number": adjustment_number,
        "credit_transaction_id": str(transaction.id),
        "amount_minor": payload.amount_minor,
        "direction": payload.direction,
        "reason": payload.reason.strip(),
    }


def patient_credit_ledger_query(
    db: Session,
    patient_id: uuid.UUID | None = None,
    search: str | None = None,
    entry_type: str | None = None,
    payment_method: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
):
    entry = PatientCreditLedgerEntry
    running_balance = func.sum(entry.debit_minor - entry.credit_minor).over(
        partition_by=entry.patient_id,
        order_by=(entry.created_at.asc(), entry.id.asc()),
        rows=(None, 0),
    ).label("running_balance_minor")
    ledger = (
        db.query(
            entry.id.label("id"),
            entry.entry_number.label("entry_number"),
            entry.patient_id.label("patient_id"),
            entry.credit_transaction_id.label("credit_transaction_id"),
            entry.payment_id.label("payment_id"),
            entry.entry_type.label("entry_type"),
            entry.description.label("description"),
            entry.debit_minor.label("debit_minor"),
            entry.credit_minor.label("credit_minor"),
            entry.payment_method.label("payment_method"),
            entry.created_at.label("created_at"),
            running_balance,
        )
        .subquery()
    )
    query = db.query(ledger, Patient.full_name, Patient.code, Patient.phone).join(
        Patient, Patient.id == ledger.c.patient_id
    )
    if patient_id:
        query = query.filter(ledger.c.patient_id == patient_id)
    if entry_type:
        query = query.filter(ledger.c.entry_type == entry_type)
    if payment_method:
        query = query.filter(ledger.c.payment_method == payment_method)
    if date_from:
        query = query.filter(ledger.c.created_at >= datetime.combine(date_from, time.min))
    if date_to:
        query = query.filter(
            ledger.c.created_at < datetime.combine(date_to + timedelta(days=1), time.min)
        )
    if search and search.strip():
        condition = partial_search_condition(
            search,
            (
                Patient.full_name,
                Patient.code,
                ledger.c.entry_number,
                ledger.c.description,
            ),
            (Patient.phone,),
        )
        query = query.filter(
            condition
        )
    return query.order_by(ledger.c.created_at.desc(), ledger.c.id.desc())


@app.get("/api/credit/ledger")
def list_patient_credit_ledger(
    patient_id: uuid.UUID | None = None,
    search: str | None = Query(default=None, max_length=200),
    entry_type: str | None = Query(default=None, pattern="^(credit_sale|credit_payment|credit_adjustment)$"),
    payment_method: str | None = Query(default=None, pattern="^(cash|card|bank_transfer|other)$"),
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Cashier", "Manager", "Pharmacist", "Accountant")),
):
    query = patient_credit_ledger_query(
        db, patient_id, search, entry_type, payment_method, date_from, date_to
    )
    total = query.count()
    rows = query.offset(offset).limit(limit).all()
    return {
        "total": total,
        "items": [
            {
                "id": str(row.id),
                "entry_number": row.entry_number,
                "patient_id": str(row.patient_id),
                "patient_name": row.full_name,
                "patient_code": row.code,
                "patient_phone": row.phone,
                "credit_transaction_id": str(row.credit_transaction_id) if row.credit_transaction_id else None,
                "payment_id": str(row.payment_id) if row.payment_id else None,
                "entry_type": row.entry_type,
                "description": row.description,
                "debit_minor": row.debit_minor,
                "credit_minor": row.credit_minor,
                "payment_method": row.payment_method,
                "created_at": row.created_at.isoformat(),
                "running_balance_minor": row.running_balance_minor,
            }
            for row in rows
        ],
    }


@app.get("/api/credit/ledger/export.xlsx")
def export_patient_credit_ledger(
    patient_id: uuid.UUID | None = None,
    search: str | None = Query(default=None, max_length=200),
    entry_type: str | None = Query(default=None, pattern="^(credit_sale|credit_payment|credit_adjustment)$"),
    payment_method: str | None = Query(default=None, pattern="^(cash|card|bank_transfer|other)$"),
    date_from: date | None = None,
    date_to: date | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Pharmacist", "Accountant")),
):
    query = patient_credit_ledger_query(
        db, patient_id, search, entry_type, payment_method, date_from, date_to
    )
    rows_from_ledger = query.all()
    rows = [
        [
            row.entry_number,
            row.created_at.isoformat(),
            row.full_name,
            row.entry_type.replace("_", " ").title(),
            row.description,
            row.debit_minor / 100,
            row.credit_minor / 100,
            row.running_balance_minor / 100,
            row.payment_method or "",
        ]
        for row in rows_from_ledger
    ]
    workbook = _make_medicine_workbook(
        "Patient Credit Ledger",
        ["Currency: SAR", f"Matching entries: {len(rows_from_ledger)}"],
        [
            "Entry ID", "Date", "Patient", "Transaction type", "Description",
            "Debit (SAR)", "Credit (SAR)", "Running balance (SAR)", "Payment method",
        ],
        rows,
    )
    return _workbook_response(workbook, "skemtron-patient-credit-ledger.xlsx")


def monthly_sales_breakdown(db: Session) -> dict:
    today = datetime.now(BUSINESS_TIMEZONE).date()
    current_month_index = today.year * 12 + today.month - 1
    month_rows = []
    for offset in range(11, -1, -1):
        month_index = current_month_index - offset
        year, month_zero_based = divmod(month_index, 12)
        month = month_zero_based + 1
        month_rows.append({
            "month": f"{year:04d}-{month:02d}",
            "label": date(year, month, 1).strftime("%b %Y"),
            "cash_minor": 0,
            "atm_minor": 0,
            "credit_minor": 0,
            "total_minor": 0,
            "sale_count": 0,
        })

    start_date = date.fromisoformat(month_rows[0]["month"] + "-01")
    next_month_index = current_month_index + 1
    next_year, next_month_zero_based = divmod(next_month_index, 12)
    end_date = date(next_year, next_month_zero_based + 1, 1)
    sales = (
        db.query(Sale)
        .filter(
            Sale.status == "posted",
            Sale.posted_at >= business_date_as_utc(start_date),
            Sale.posted_at < business_date_as_utc(end_date),
        )
        .all()
    )
    rows_by_month = {row["month"]: row for row in month_rows}
    for sale in sales:
        if not sale.posted_at:
            continue
        local_month = sale.posted_at.replace(tzinfo=timezone.utc).astimezone(
            BUSINESS_TIMEZONE
        ).strftime("%Y-%m")
        row = rows_by_month.get(local_month)
        if not row:
            continue
        method = sale.payment_method.lower()
        if method == "cash":
            row["cash_minor"] += sale.total_minor
        elif method in {"card", "bank", "atm", "mada"}:
            row["atm_minor"] += sale.total_minor
        elif method == "credit":
            row["credit_minor"] += sale.total_minor
        row["total_minor"] += sale.total_minor
        row["sale_count"] += 1

    language_counts = dict(
        db.query(Patient.primary_language, func.count(Patient.id))
        .group_by(Patient.primary_language)
        .all()
    )
    total_sales_minor = sum(row["total_minor"] for row in month_rows)
    recent_months = month_rows[-3:]
    projected_monthly_minor = round(
        sum(row["total_minor"] for row in recent_months) / len(recent_months)
    )
    return {
        "patient_language_counts": language_counts,
        "monthly_sales": month_rows,
        "totals_by_method": {
            "cash_minor": sum(row["cash_minor"] for row in month_rows),
            "atm_minor": sum(row["atm_minor"] for row in month_rows),
            "credit_minor": sum(row["credit_minor"] for row in month_rows),
            "total_minor": total_sales_minor,
        },
        "average_monthly_minor": round(total_sales_minor / len(month_rows)),
        "projections": {
            "basis_months": 3,
            "conservative_minor": round(projected_monthly_minor * 3 * 0.9),
            "expected_minor": projected_monthly_minor * 3,
            "optimistic_minor": round(projected_monthly_minor * 3 * 1.1),
        },
    }


@app.get("/api/analytics/dashboard")
def get_dashboard_analytics(db: Session = Depends(get_db)):
    return monthly_sales_breakdown(db)


@app.post("/api/accounts", response_model=AccountResponse, status_code=status.HTTP_201_CREATED)
def create_account(
    payload: AccountCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Accountant")),
):
    existing = db.query(Account).filter(Account.code == payload.code.strip()).first()
    if existing:
        raise HTTPException(status_code=409, detail="An account with this code already exists")

    account = Account(
        code=payload.code.strip(),
        name=payload.name.strip(),
        account_type=payload.account_type,
        is_active=True,
    )
    db.add(account)
    db.commit()
    db.refresh(account)
    return account


@app.get("/api/accounts", response_model=list[AccountResponse])
def list_accounts(db: Session = Depends(get_db)):
    return db.query(Account).filter(Account.is_active.is_(True)).order_by(Account.code.asc()).all()


@app.post(
    "/api/journal-entries",
    response_model=JournalEntryResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_journal_entry(
    payload: JournalEntryCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Accountant")),
):
    if db.query(JournalEntry).filter(JournalEntry.entry_number == payload.entry_number.strip()).first():
        raise HTTPException(status_code=409, detail="This journal entry number already exists")

    debit_total = sum(line.debit_minor for line in payload.lines)
    credit_total = sum(line.credit_minor for line in payload.lines)
    if debit_total != credit_total:
        raise HTTPException(
            status_code=422,
            detail="Journal entry is unbalanced: debits must equal credits",
        )
    if debit_total == 0:
        raise HTTPException(status_code=422, detail="Journal entry cannot have a zero total")

    for line in payload.lines:
        account = db.get(Account, line.account_id)
        if not account or not account.is_active:
            raise HTTPException(status_code=404, detail="Account not found or inactive")

    entry = JournalEntry(
        entry_number=payload.entry_number.strip(),
        description=payload.description.strip(),
        entry_date=payload.entry_date,
        status="posted",
        posted_at=datetime.now(timezone.utc),
    )
    db.add(entry)
    db.flush()

    for line in payload.lines:
        db.add(
            JournalLine(
                journal_entry_id=entry.id,
                account_id=line.account_id,
                debit_minor=line.debit_minor,
                credit_minor=line.credit_minor,
            )
        )

    db.commit()
    db.refresh(entry)
    return entry


@app.get("/api/journal-entries", response_model=list[JournalEntryResponse])
def list_journal_entries(
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    return db.query(JournalEntry).order_by(JournalEntry.entry_date.desc()).limit(limit).all()


def daily_sales_breakdown(db: Session, session_date: date) -> dict[str, int]:
    start = business_date_as_utc(session_date)
    end = business_date_as_utc(session_date + timedelta(days=1))
    breakdown = {"cash_minor": 0, "atm_minor": 0, "credit_minor": 0}
    sales = (
        db.query(Sale)
        .filter(
            Sale.status == "posted",
            Sale.posted_at >= start,
            Sale.posted_at < end,
        )
        .all()
    )
    for sale in sales:
        method = sale.payment_method.lower()
        if method == "cash":
            breakdown["cash_minor"] += sale.total_minor
        elif method in {"card", "bank", "atm", "mada"}:
            breakdown["atm_minor"] += sale.total_minor
        elif method == "credit":
            breakdown["credit_minor"] += sale.total_minor
    return breakdown


def business_date_as_utc(value: date) -> datetime:
    return datetime.combine(value, time.min, tzinfo=BUSINESS_TIMEZONE).astimezone(
        timezone.utc
    ).replace(tzinfo=None)


@app.get("/api/cash-close/summary")
def get_cash_close_summary(session_date: date, db: Session = Depends(get_db)):
    breakdown = daily_sales_breakdown(db, session_date)
    return {
        **breakdown,
        "total_sale_minor": sum(breakdown.values()),
    }


@app.post("/api/cash-close", response_model=CashCloseResponse, status_code=status.HTTP_201_CREATED)
def close_cash_session(
    payload: CashCloseCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Cashier", "Accountant")),
):
    breakdown = daily_sales_breakdown(db, payload.session_date)
    expected_cash_minor = (
        payload.opening_cash_minor + breakdown["cash_minor"] - payload.expense_minor
    )
    total_sale_minor = sum(breakdown.values())
    variance = payload.counted_cash_minor - expected_cash_minor
    close = CashSession(
        session_date=payload.session_date,
        opening_cash_minor=payload.opening_cash_minor,
        expected_cash_minor=expected_cash_minor,
        counted_cash_minor=payload.counted_cash_minor,
        variance_minor=variance,
        cash_sale_minor=breakdown["cash_minor"],
        atm_sale_minor=breakdown["atm_minor"],
        credit_sale_minor=breakdown["credit_minor"],
        total_sale_minor=total_sale_minor,
        expense_minor=payload.expense_minor,
        expense_description=payload.expense_description,
        atm_balance_minor=breakdown["atm_minor"],
        status="balanced" if variance == 0 else "variance",
    )
    db.add(close)
    db.commit()
    db.refresh(close)
    return close


@app.get("/api/cash-close", response_model=list[CashCloseResponse])
def list_cash_sessions(db: Session = Depends(get_db)):
    return db.query(CashSession).order_by(CashSession.session_date.desc()).all()


def monthly_reconciliation_response(
    sheet: MonthlyReconciliationSheet,
    db: Session,
) -> dict:
    month_days = monthrange(sheet.year, sheet.month)[1]
    saved_entries = (
        db.query(MonthlyReconciliationEntry)
        .filter(MonthlyReconciliationEntry.sheet_id == sheet.id)
        .order_by(MonthlyReconciliationEntry.day)
        .all()
    )
    saved_by_day = {entry.day: entry for entry in saved_entries}
    cumulative = 0
    total_sales = 0
    total_atm = 0
    total_expenses = 0
    total_daily_balances = 0
    entries = []
    for day in range(1, month_days + 1):
        stored = saved_by_day.get(day)
        total = stored.total_sale_minor if stored else 0
        atm = stored.atm_sale_minor if stored else 0
        expense = stored.expense_minor if stored else 0
        daily_balance = total - atm - expense
        cumulative += daily_balance
        total_sales += total
        total_atm += atm
        total_expenses += expense
        total_daily_balances += daily_balance
        if stored:
            entries.append(
                {
                    "day": day,
                    "total_sale_minor": total,
                    "atm_sale_minor": atm,
                    "expense_minor": expense,
                    "daily_balance_minor": daily_balance,
                    "cumulative_balance_minor": cumulative,
                }
            )
    return {
        "id": sheet.id,
        "year": sheet.year,
        "month": sheet.month,
        "month_days": month_days,
        "entries": entries,
        "total_monthly_sales_minor": total_sales,
        "total_monthly_atm_sales_minor": total_atm,
        "total_monthly_expenses_minor": total_expenses,
        "total_daily_balances_minor": total_daily_balances,
        "final_cumulative_balance_minor": cumulative,
        "created_at": sheet.created_at,
        "updated_at": sheet.updated_at,
    }


def get_monthly_reconciliation_sheet(
    db: Session,
    year: int,
    month: int,
) -> MonthlyReconciliationSheet:
    if not 1900 <= year <= 2200 or not 1 <= month <= 12:
        raise HTTPException(status_code=422, detail="Choose a valid month and year")
    sheet = (
        db.query(MonthlyReconciliationSheet)
        .filter(
            MonthlyReconciliationSheet.year == year,
            MonthlyReconciliationSheet.month == month,
        )
        .first()
    )
    if sheet is None:
        raise HTTPException(status_code=404, detail="Monthly reconciliation sheet not found")
    return sheet


def validate_reconciliation_export_range(
    year: int,
    month: int,
    from_day: int | None,
    to_day: int | None,
) -> tuple[int | None, int | None]:
    days_in_month = monthrange(year, month)[1]
    if from_day is not None and from_day > days_in_month:
        raise HTTPException(status_code=422, detail="Start day does not exist in this month")
    if to_day is not None and to_day > days_in_month:
        raise HTTPException(status_code=422, detail="End day does not exist in this month")
    selected_from = from_day or (to_day if to_day is not None else None)
    selected_to = to_day or (from_day if from_day is not None else None)
    if selected_from is not None and selected_to is not None and selected_from > selected_to:
        raise HTTPException(status_code=422, detail="Start day must not be after end day")
    return selected_from, selected_to


@app.get(
    "/api/reconciliation/monthly",
    response_model=list[MonthlyReconciliationHistoryResponse],
)
def list_monthly_reconciliation_sheets(db: Session = Depends(get_db)):
    sheets = (
        db.query(MonthlyReconciliationSheet)
        .order_by(
            MonthlyReconciliationSheet.year.desc(),
            MonthlyReconciliationSheet.month.desc(),
        )
        .all()
    )
    if not sheets:
        return []
    counts = dict(
        db.query(
            MonthlyReconciliationEntry.sheet_id,
            func.count(MonthlyReconciliationEntry.id),
        )
        .filter(MonthlyReconciliationEntry.sheet_id.in_([sheet.id for sheet in sheets]))
        .group_by(MonthlyReconciliationEntry.sheet_id)
        .all()
    )
    return [
        {
            "id": sheet.id,
            "year": sheet.year,
            "month": sheet.month,
            "entry_count": counts.get(sheet.id, 0),
            "updated_at": sheet.updated_at,
        }
        for sheet in sheets
    ]


@app.post(
    "/api/reconciliation/monthly",
    response_model=MonthlyReconciliationSheetResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_monthly_reconciliation_sheet(
    payload: MonthlyReconciliationSheetCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Cashier", "Accountant")),
):
    existing = (
        db.query(MonthlyReconciliationSheet)
        .filter(
            MonthlyReconciliationSheet.year == payload.year,
            MonthlyReconciliationSheet.month == payload.month,
        )
        .first()
    )
    if existing is not None:
        raise HTTPException(status_code=409, detail="A sheet already exists for this month")
    sheet = MonthlyReconciliationSheet(year=payload.year, month=payload.month)
    db.add(sheet)
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="A sheet already exists for this month",
        ) from error
    db.refresh(sheet)
    return monthly_reconciliation_response(sheet, db)


@app.get(
    "/api/reconciliation/monthly/{year}/{month}",
    response_model=MonthlyReconciliationSheetResponse,
)
def get_monthly_reconciliation(
    year: int,
    month: int,
    db: Session = Depends(get_db),
):
    sheet = get_monthly_reconciliation_sheet(db, year, month)
    return monthly_reconciliation_response(sheet, db)


@app.put(
    "/api/reconciliation/monthly/{year}/{month}/entries/{day}",
    response_model=MonthlyReconciliationSheetResponse,
)
def upsert_monthly_reconciliation_entry(
    year: int,
    month: int,
    day: int,
    payload: MonthlyReconciliationEntryUpsert,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Cashier", "Accountant")),
):
    sheet = get_monthly_reconciliation_sheet(db, year, month)
    if not 1 <= day <= monthrange(year, month)[1]:
        raise HTTPException(status_code=422, detail="This calendar day does not exist")
    entry = (
        db.query(MonthlyReconciliationEntry)
        .filter(
            MonthlyReconciliationEntry.sheet_id == sheet.id,
            MonthlyReconciliationEntry.day == day,
        )
        .first()
    )
    if entry is None:
        entry = MonthlyReconciliationEntry(sheet_id=sheet.id, day=day)
        db.add(entry)
    entry.total_sale_minor = payload.total_sale_minor
    entry.atm_sale_minor = payload.atm_sale_minor
    entry.expense_minor = payload.expense_minor
    sheet.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="This daily entry was changed by another request; reload the sheet",
        ) from error
    db.refresh(sheet)
    return monthly_reconciliation_response(sheet, db)


@app.delete(
    "/api/reconciliation/monthly/{year}/{month}/entries/{day}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_monthly_reconciliation_entry(
    year: int,
    month: int,
    day: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Cashier", "Accountant")),
):
    sheet = get_monthly_reconciliation_sheet(db, year, month)
    if not 1 <= day <= monthrange(year, month)[1]:
        raise HTTPException(status_code=422, detail="This calendar day does not exist")
    entry = (
        db.query(MonthlyReconciliationEntry)
        .filter(
            MonthlyReconciliationEntry.sheet_id == sheet.id,
            MonthlyReconciliationEntry.day == day,
        )
        .first()
    )
    if entry is None:
        raise HTTPException(status_code=404, detail="Daily reconciliation entry not found")
    db.delete(entry)
    sheet.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def reconciliation_export_response(
    year: int,
    month: int,
    db: Session,
    from_day: int | None,
    to_day: int | None,
    summary_only: bool,
    file_type: str,
):
    from app.reconciliation_reports import (
        build_excel_reconciliation_report,
        build_pdf_reconciliation_report,
    )

    sheet = get_monthly_reconciliation_sheet(db, year, month)
    selected_from, selected_to = validate_reconciliation_export_range(
        year,
        month,
        from_day,
        to_day,
    )
    payload = monthly_reconciliation_response(sheet, db)
    generated_at = datetime.now(BUSINESS_TIMEZONE)
    if file_type == "xlsx":
        content = build_excel_reconciliation_report(
            payload,
            generated_at,
            selected_from,
            selected_to,
            summary_only,
        )
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        content = build_pdf_reconciliation_report(
            payload,
            generated_at,
            selected_from,
            selected_to,
            summary_only,
        )
        media_type = "application/pdf"
    filename = f"monthly-sales-reconciliation-{year}-{month:02}.{file_type}"
    return StreamingResponse(
        iter([content]),
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/reconciliation/monthly/{year}/{month}/export.xlsx")
def export_monthly_reconciliation_excel(
    year: int,
    month: int,
    from_day: int | None = Query(default=None, ge=1, le=31),
    to_day: int | None = Query(default=None, ge=1, le=31),
    summary_only: bool = False,
    db: Session = Depends(get_db),
):
    return reconciliation_export_response(
        year, month, db, from_day, to_day, summary_only, "xlsx"
    )


@app.get("/api/reconciliation/monthly/{year}/{month}/export.pdf")
def export_monthly_reconciliation_pdf(
    year: int,
    month: int,
    from_day: int | None = Query(default=None, ge=1, le=31),
    to_day: int | None = Query(default=None, ge=1, le=31),
    summary_only: bool = False,
    db: Session = Depends(get_db),
):
    return reconciliation_export_response(
        year, month, db, from_day, to_day, summary_only, "pdf"
    )


@app.post("/api/sms-campaigns", response_model=SmsCampaignResponse, status_code=status.HTTP_201_CREATED)
def create_sms_campaign(payload: SmsCampaignCreate, db: Session = Depends(get_db)):
    import json

    campaign = SmsCampaign(
        name=payload.name.strip(),
        pharmacy_name=payload.pharmacy_name.strip(),
        status="draft",
        templates_json=json.dumps(payload.templates, ensure_ascii=False),
    )
    db.add(campaign)
    db.commit()
    db.refresh(campaign)
    return campaign


SMS_TEMPLATES = {
    "African": "Thank you for choosing {pharmacy}. We look forward to serving you again.",
    "English": "Thank you for choosing {pharmacy}. We look forward to serving you again.",
    "Urdu": "{pharmacy} کو منتخب کرنے کا شکریہ۔ ہم آپ کی دوبارہ خدمت کرنے کے منتظر ہیں۔",
    "Bengali": "SKEMTRON Pharmacy-কে বেছে নেওয়ার জন্য ধন্যবাদ। पेशादার خدماتের জন্য আমাদের দেখুন।",
    "Arabic": "شكراً لاختيارك {pharmacy}. نتطلع إلى خدمتك مجدداً.",
    "Hindi": "{pharmacy} चुनने के लिए धन्यवाद। हम आपकी फिर से सेवा करने के लिए उत्साहित हैं।",
}


def render_sms_template(template: str, pharmacy_name: str) -> str:
    return template.replace("{pharmacy}", pharmacy_name).replace(
        "SKEMTRON Pharmacy",
        pharmacy_name,
    ).strip()


@app.post("/api/sms-campaigns/{campaign_id}/prepare")
def prepare_sms_campaign(campaign_id: str, db: Session = Depends(get_db)):
    import uuid
    import json

    try:
        parsed_id = uuid.UUID(campaign_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Campaign not found") from exc

    campaign = db.get(SmsCampaign, parsed_id)
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")

    eligible = db.query(Patient).filter(
        Patient.marketing_consent.is_(True),
        Patient.phone.is_not(None),
        Patient.marketing_unsubscribed.is_(False),
    ).all()
    try:
        templates = json.loads(campaign.templates_json or "{}")
    except json.JSONDecodeError:
        templates = {}
    created = 0
    for patient in eligible:
        if db.query(SmsMessage).filter(
            SmsMessage.campaign_id == campaign.id,
            SmsMessage.patient_id == patient.id,
        ).first():
            continue
        db.add(
            SmsMessage(
                campaign_id=campaign.id,
                patient_id=patient.id,
                language=patient.primary_language,
                body=(
                    render_sms_template(
                        templates.get(
                        patient.primary_language,
                        SMS_TEMPLATES.get(patient.primary_language, SMS_TEMPLATES["English"]),
                        ),
                        campaign.pharmacy_name,
                    )
                ),
                status="pending",
            )
        )
        created += 1

    campaign.status = "prepared"
    db.commit()
    return {"campaign_id": str(campaign.id), "messages_prepared": created}


@app.get("/api/sms-campaigns")
def list_sms_campaigns(db: Session = Depends(get_db)):
    campaigns = db.query(SmsCampaign).order_by(SmsCampaign.created_at.desc()).all()
    return [
        {
            "id": str(campaign.id),
            "name": campaign.name,
            "pharmacy_name": campaign.pharmacy_name,
            "status": campaign.status,
        }
        for campaign in campaigns
    ]


@app.get("/api/sms-campaigns/{campaign_id}/preview")
def preview_sms_campaign(campaign_id: str, db: Session = Depends(get_db)):
    import json
    import uuid

    try:
        parsed_id = uuid.UUID(campaign_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Campaign not found") from exc

    campaign = db.get(SmsCampaign, parsed_id)
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")

    try:
        templates = json.loads(campaign.templates_json or "{}")
    except json.JSONDecodeError:
        templates = {}

    eligible = db.query(Patient).filter(
        Patient.marketing_consent.is_(True),
        Patient.marketing_unsubscribed.is_(False),
        Patient.phone.is_not(None),
    ).all()
    by_language: dict[str, int] = {}
    previews: list[dict] = []
    for patient in eligible:
        language = patient.primary_language
        by_language[language] = by_language.get(language, 0) + 1
        previews.append({
            "patient_id": str(patient.id),
            "patient_name": patient.full_name,
            "language": language,
            "message": (
                render_sms_template(
                    templates.get(
                        language,
                        SMS_TEMPLATES.get(language, SMS_TEMPLATES["English"]),
                    ),
                    campaign.pharmacy_name,
                )
            ),
        })

    return {
        "campaign_id": str(campaign.id),
        "pharmacy_name": campaign.pharmacy_name,
        "campaign_name": campaign.name,
        "pharmacy_name": campaign.pharmacy_name,
        "recipient_count": len(previews),
        "language_counts": by_language,
        "estimated_cost_minor": len(previews) * 100,
        "previews": previews[:100],
    }


@app.get("/api/sms-campaigns/{campaign_id}/report")
def sms_campaign_report(campaign_id: str, db: Session = Depends(get_db)):
    import uuid

    try:
        parsed_id = uuid.UUID(campaign_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Campaign not found") from exc

    campaign = db.get(SmsCampaign, parsed_id)
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")

    messages = db.query(SmsMessage).filter(SmsMessage.campaign_id == campaign.id).all()
    statuses: dict[str, int] = {}
    details = []
    for message in messages:
        statuses[message.status] = statuses.get(message.status, 0) + 1
        patient = db.get(Patient, message.patient_id)
        details.append({
            "patient_id": str(message.patient_id),
            "patient_name": patient.full_name if patient else "",
            "language": message.language,
            "status": message.status,
            "provider_message_id": message.provider_message_id,
            "error": message.error_message,
        })
    return {
        "campaign_id": str(campaign.id),
        "campaign_name": campaign.name,
        "status": campaign.status,
        "statuses": statuses,
        "messages": details,
    }


@app.post("/api/patients/{patient_id}/unsubscribe")
def unsubscribe_patient(patient_id: str, db: Session = Depends(get_db)):
    import uuid

    try:
        parsed_id = uuid.UUID(patient_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Patient not found") from exc

    patient = db.get(Patient, parsed_id)
    if not patient:
        raise HTTPException(status_code=404, detail="Patient not found")
    patient.marketing_unsubscribed = True
    db.commit()
    return {"patient_id": str(patient.id), "marketing_unsubscribed": True}


@app.post("/api/sms-campaigns/{campaign_id}/send")
def send_sms_campaign(
    campaign_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager")),
):
    if not settings.sms_gateway_url or not settings.sms_gateway_api_key:
        raise HTTPException(
            status_code=503,
            detail="SMS gateway is not configured",
        )

    try:
        parsed_id = uuid.UUID(campaign_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Campaign not found") from exc

    campaign = db.get(SmsCampaign, parsed_id)
    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")

    pending = db.query(SmsMessage).filter(
        SmsMessage.campaign_id == campaign.id,
        SmsMessage.status == "pending",
    ).all()
    sent = 0
    failed = 0

    with httpx.Client(timeout=15.0) as client:
        for message in pending:
            patient = db.get(Patient, message.patient_id)
            if not patient or not patient.phone or not patient.marketing_consent or patient.marketing_unsubscribed:
                message.status = "skipped"
                continue
            try:
                response = client.post(
                    settings.sms_gateway_url,
                    headers={
                        "Authorization": f"Bearer {settings.sms_gateway_api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "to": patient.phone,
                        "body": message.body,
                        "language": message.language,
                        "campaign_id": str(campaign.id),
                        "message_id": str(message.id),
                    },
                )
                response.raise_for_status()
                message.status = "sent"
                try:
                    response_data = response.json()
                    message.provider_message_id = str(
                        response_data.get("message_id")
                        or response_data.get("id")
                        or ""
                    ) or None
                except Exception:
                    message.provider_message_id = None
                sent += 1
            except httpx.HTTPError as exc:
                message.status = "failed"
                message.error_message = str(exc)[:500]
                failed += 1

    campaign.status = "completed" if failed == 0 else "completed_with_errors"
    db.commit()
    return {
        "campaign_id": str(campaign.id),
        "sent": sent,
        "failed": failed,
        "sent_by": user.username,
    }


@app.get("/api/reports/sales.xlsx")
def sales_excel(db: Session = Depends(get_db)):
    sales = db.query(Sale).order_by(Sale.posted_at.desc()).all()
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sales"
    sheet.append(["Receipt", "Payment", "Subtotal", "Tax", "Total", "Paid", "Change", "Status"])
    for sale in sales:
        sheet.append([
            sale.receipt_number,
            sale.payment_method,
            sale.subtotal_minor,
            sale.tax_minor,
            sale.total_minor,
            sale.amount_paid_minor,
            sale.change_minor,
            sale.status,
        ])

    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=skemtron-sales.xlsx"},
    )


@app.get("/api/reports/sales.pdf")
def sales_pdf(db: Session = Depends(get_db)):
    sales = db.query(Sale).order_by(Sale.posted_at.desc()).all()
    output = BytesIO()
    pdf = canvas.Canvas(output, pagesize=A4)
    pdf.setTitle("SKEMTRON Sales Report")
    pdf.drawString(40, 820, "SKEMTRON TECHNOLOGIES")
    pdf.drawString(40, 800, "Sales Report")
    y = 770
    for sale in sales[:40]:
        pdf.drawString(
            40,
            y,
            f"{sale.receipt_number} | {sale.payment_method} | Total {sale.total_minor} | {sale.status}",
        )
        y -= 22
    pdf.save()
    output.seek(0)
    return StreamingResponse(
        output,
        media_type="application/pdf",
        headers={"Content-Disposition": "attachment; filename=skemtron-sales.pdf"},
    )


def excel_report(title: str, headers: list[str], rows: list[list[object]], filename: str):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = title[:31]
    sheet.append(["SKEMTRON TECHNOLOGIES", title])
    sheet.append(headers)
    for row in rows:
        sheet.append(row)
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


def pdf_report(title: str, rows: list[str], filename: str):
    output = BytesIO()
    pdf = canvas.Canvas(output, pagesize=A4)
    pdf.setTitle(f"SKEMTRON - {title}")
    pdf.drawString(40, 820, "SKEMTRON TECHNOLOGIES")
    pdf.drawString(40, 800, title)
    y = 770
    for row in rows[:40]:
        pdf.drawString(40, y, str(row)[:120])
        y -= 22
    pdf.save()
    output.seek(0)
    return StreamingResponse(
        output,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@app.get("/api/reports/suppliers.xlsx")
def supplier_excel(db: Session = Depends(get_db)):
    suppliers = db.query(Supplier).order_by(Supplier.name.asc()).all()
    rows = [
        [supplier.code, supplier.name, supplier.contact_name or "", supplier.phone or "", supplier.email or ""]
        for supplier in suppliers
    ]
    return excel_report(
        "Supplier Statement",
        ["Code", "Supplier", "Contact", "Phone", "Email"],
        rows,
        "skemtron-suppliers.xlsx",
    )


@app.get("/api/reports/patients.xlsx")
def patient_excel(db: Session = Depends(get_db)):
    patients = db.query(Patient).order_by(Patient.full_name.asc()).all()
    rows = [
        [patient.code, patient.full_name, patient.phone or "", patient.primary_language, "Yes" if patient.marketing_consent else "No"]
        for patient in patients
    ]
    return excel_report(
        "Patient Registration Report",
        ["Patient ID", "Name", "Mobile", "Primary Language", "SMS Consent"],
        rows,
        "skemtron-patients.xlsx",
    )


@app.get("/api/reports/cash.xlsx")
def cash_excel(db: Session = Depends(get_db)):
    sessions = db.query(CashSession).order_by(CashSession.session_date.desc()).all()
    rows = [
        [
            session.session_date,
            session.cash_sale_minor,
            session.atm_sale_minor,
            session.credit_sale_minor,
            session.total_sale_minor,
            session.expense_minor,
            session.expense_description or "",
            session.opening_cash_minor,
            session.expected_cash_minor,
            session.counted_cash_minor,
            session.atm_balance_minor,
            session.variance_minor,
            session.status,
        ]
        for session in sessions
    ]
    return excel_report(
        "Cash Reconciliation Report",
        [
            "Date",
            "Cash Sale",
            "ATM Sale",
            "Credit Sale",
            "Total Sale",
            "Expense",
            "Expense Description",
            "Opening Cash",
            "Expected Cash",
            "Counted Cash",
            "ATM Balance",
            "Variance",
            "Status",
        ],
        rows,
        "skemtron-cash.xlsx",
    )


@app.get("/api/reports/journals.xlsx")
def journal_excel(db: Session = Depends(get_db)):
    entries = db.query(JournalEntry).order_by(JournalEntry.entry_date.desc()).all()
    rows = [
        [entry.entry_number, entry.entry_date, entry.description, entry.status]
        for entry in entries
    ]
    return excel_report(
        "General Journal Report",
        ["Entry", "Date", "Description", "Status"],
        rows,
        "skemtron-journal.xlsx",
    )


@app.get("/api/reports/profit-loss.xlsx")
def profit_loss_excel(db: Session = Depends(get_db)):
    sales = db.query(Sale).all()
    purchase_invoices = db.query(PurchaseInvoice).all()
    revenue = sum(sale.total_minor for sale in sales)
    purchase_cost = sum(invoice.total_minor for invoice in purchase_invoices)
    gross_result = revenue - purchase_cost
    rows = [
        ["Revenue", revenue],
        ["Supplier Purchase Costs", purchase_cost],
        ["Gross Result", gross_result],
    ]
    return excel_report(
        "Profit and Loss Report",
        ["Category", "Amount Minor Units"],
        rows,
        "skemtron-profit-loss.xlsx",
    )


@app.get("/api/reports/projections.xlsx")
def projection_excel(db: Session = Depends(get_db)):
    sales = db.query(Sale).all()
    monthly_revenue = sum(sale.total_minor for sale in sales)
    conservative = int(monthly_revenue * 0.85)
    expected = int(monthly_revenue)
    optimistic = int(monthly_revenue * 1.15)
    rows = [
        ["Conservative forecast", conservative, "Projection based on 85% of recorded revenue"],
        ["Expected forecast", expected, "Projection based on recorded revenue"],
        ["Optimistic forecast", optimistic, "Projection based on 115% of recorded revenue"],
    ]
    return excel_report(
        "Financial Projections",
        ["Scenario", "Projected Revenue Minor Units", "Methodology"],
        rows,
        "skemtron-projections.xlsx",
    )


@app.get("/api/reports/suppliers.pdf")
def supplier_pdf(db: Session = Depends(get_db)):
    suppliers = db.query(Supplier).order_by(Supplier.name.asc()).all()
    rows = [
        f"{supplier.code} | {supplier.name} | {supplier.phone or '-'} | {supplier.email or '-'}"
        for supplier in suppliers
    ]
    return pdf_report("Supplier Statements", rows or ["No suppliers"], "skemtron-suppliers.pdf")


@app.get("/api/reports/patients.pdf")
def patient_pdf(db: Session = Depends(get_db)):
    patients = db.query(Patient).order_by(Patient.full_name.asc()).all()
    rows = [
        f"{patient.code} | {patient.full_name} | {patient.primary_language} | SMS consent: {'Yes' if patient.marketing_consent else 'No'}"
        for patient in patients
    ]
    return pdf_report("Patient Registration Report", rows or ["No patients"], "skemtron-patients.pdf")


@app.get("/api/reports/cash.pdf")
def cash_pdf(db: Session = Depends(get_db)):
    sessions = db.query(CashSession).order_by(CashSession.session_date.desc()).all()
    rows = []
    for session in sessions:
        rows.extend(
            [
                f"{session.session_date} | Cash sale {session.cash_sale_minor} | ATM sale {session.atm_sale_minor} | Credit sale {session.credit_sale_minor}",
                f"Total sale {session.total_sale_minor} | Expense {session.expense_minor} | {session.expense_description or 'No description'}",
                f"Opening {session.opening_cash_minor} | Expected {session.expected_cash_minor} | Cash balance {session.counted_cash_minor} | ATM balance {session.atm_balance_minor} | Variance {session.variance_minor} | {session.status}",
            ]
        )
    return pdf_report("Cash Reconciliation Report", rows or ["No cash sessions"], "skemtron-cash.pdf")


@app.get("/api/reports/journals.pdf")
def journal_pdf(db: Session = Depends(get_db)):
    entries = db.query(JournalEntry).order_by(JournalEntry.entry_date.desc()).all()
    rows = [
        f"{entry.entry_number} | {entry.entry_date} | {entry.description} | {entry.status}"
        for entry in entries
    ]
    return pdf_report("General Journal Report", rows or ["No journal entries"], "skemtron-journal.pdf")


@app.get("/api/reports/profit-loss.pdf")
def profit_loss_pdf(db: Session = Depends(get_db)):
    revenue = sum(sale.total_minor for sale in db.query(Sale).all())
    purchase_cost = sum(invoice.total_minor for invoice in db.query(PurchaseInvoice).all())
    rows = [
        f"Revenue: {revenue}",
        f"Supplier Purchase Costs: {purchase_cost}",
        f"Gross Result: {revenue - purchase_cost}",
    ]
    return pdf_report("Profit and Loss Report", rows, "skemtron-profit-loss.pdf")


@app.get("/api/reports/projections.pdf")
def projection_pdf(db: Session = Depends(get_db)):
    monthly_revenue = sum(sale.total_minor for sale in db.query(Sale).all())
    rows = [
        f"ESTIMATE - Conservative: {int(monthly_revenue * 0.85)}",
        f"ESTIMATE - Expected: {int(monthly_revenue)}",
        f"ESTIMATE - Optimistic: {int(monthly_revenue * 1.15)}",
        "Projection methodology: 85%, 100%, and 115% of recorded revenue.",
    ]
    return pdf_report("Financial Projections", rows, "skemtron-projections.pdf")


@app.get("/api/reports/cards.xlsx")
def card_excel(db: Session = Depends(get_db)):
    sales = db.query(Sale).filter(Sale.payment_method.in_(["card", "bank"])).all()
    rows = [
        [sale.receipt_number, sale.payment_method, sale.total_minor, sale.posted_at, sale.status]
        for sale in sales
    ]
    return excel_report(
        "Card and Bank Settlement Report",
        ["Receipt", "Payment Method", "Amount", "Posted At", "Status"],
        rows,
        "skemtron-card-settlements.xlsx",
    )


@app.get("/api/reports/cards.pdf")
def card_pdf(db: Session = Depends(get_db)):
    sales = db.query(Sale).filter(Sale.payment_method.in_(["card", "bank"])).all()
    rows = [
        f"{sale.receipt_number} | {sale.payment_method} | Amount {sale.total_minor} | {sale.status}"
        for sale in sales
    ]
    return pdf_report("Card and Bank Settlement Report", rows or ["No card or bank settlements"], "skemtron-card-settlements.pdf")


@app.get("/api/reports/sms.xlsx")
def sms_excel(db: Session = Depends(get_db)):
    messages = db.query(SmsMessage).all()
    rows = [
        [message.language, message.status, message.body]
        for message in messages
    ]
    return excel_report(
        "SMS Campaign Delivery Report",
        ["Language", "Status", "Message"],
        rows,
        "skemtron-sms.xlsx",
    )


@app.get("/api/reports/sms.pdf")
def sms_pdf(db: Session = Depends(get_db)):
    messages = db.query(SmsMessage).all()
    rows = [
        f"{message.language} | {message.status} | {message.body[:80]}"
        for message in messages
    ]
    return pdf_report("SMS Campaign Delivery Report", rows or ["No SMS messages"], "skemtron-sms.pdf")


@app.post("/api/sync/operations", response_model=SyncOperationResponse)
def submit_sync_operation(payload: SyncOperationCreate, db: Session = Depends(get_db)):
    canonical_payload = json.dumps(payload.payload, sort_keys=True, separators=(",", ":"))
    payload_hash = hashlib.sha256(canonical_payload.encode("utf-8")).hexdigest()

    existing = (
        db.query(SyncOperation)
        .filter(SyncOperation.idempotency_key == payload.idempotency_key)
        .first()
    )
    if existing:
        if existing.payload_hash != payload_hash:
            raise HTTPException(
                status_code=409,
                detail="The idempotency key was already used with a different payload",
            )
        return existing

    operation = SyncOperation(
        idempotency_key=payload.idempotency_key,
        entity_type=payload.entity_type,
        entity_id=payload.entity_id,
        operation=payload.operation,
        payload_hash=payload_hash,
        status="applied",
        applied_at=datetime.now(timezone.utc),
    )
    db.add(operation)
    db.commit()
    db.refresh(operation)
    return operation


@app.get("/api/sync/operations", response_model=list[SyncOperationResponse])
def list_sync_operations(
    status_filter: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
):
    query = db.query(SyncOperation)
    if status_filter:
        query = query.filter(SyncOperation.status == status_filter)
    return query.order_by(SyncOperation.created_at.desc()).all()


def clinical_book_response(db: Session, book: ClinicalReferenceBook) -> dict:
    counts = (
        db.query(ClinicalTreatment.verified, func.count(ClinicalTreatment.id))
        .filter(ClinicalTreatment.reference_book_id == book.id)
        .group_by(ClinicalTreatment.verified)
        .all()
    )
    count_by_status = {verified: count for verified, count in counts}
    return {
        "id": book.id,
        "title": book.title,
        "edition": book.edition,
        "publication_year": book.publication_year,
        "original_filename": book.original_filename,
        "status": book.status,
        "page_count": book.page_count,
        "processed_pages": book.processed_pages,
        "processing_error": book.processing_error,
        "potentially_outdated": book.potentially_outdated,
        "draft_count": count_by_status.get(False, 0),
        "verified_count": count_by_status.get(True, 0),
        "created_at": book.created_at,
    }


def clinical_treatment_response(
    db: Session,
    treatment: ClinicalTreatment,
    book: ClinicalReferenceBook | None = None,
    synonyms: list[str] | None = None,
) -> dict:
    book = book or db.get(ClinicalReferenceBook, treatment.reference_book_id)
    if synonyms is None:
        aliases = (
            db.query(ClinicalDiagnosisAlias.name)
            .filter(ClinicalDiagnosisAlias.treatment_id == treatment.id)
            .order_by(ClinicalDiagnosisAlias.name)
            .all()
        )
        synonyms = [alias[0] for alias in aliases]
    return {
        "id": treatment.id,
        "reference_book_id": treatment.reference_book_id,
        "diagnosis": treatment.diagnosis,
        "synonyms": synonyms,
        "generic_name": treatment.generic_name,
        "brand_name": treatment.brand_name,
        "strength": treatment.strength,
        "dose": treatment.dose,
        "route": treatment.route,
        "frequency": treatment.frequency,
        "duration": treatment.duration,
        "patient_category": treatment.patient_category,
        "weight_based_dose": treatment.weight_based_dose,
        "treatment_option": treatment.treatment_option,
        "maximum_dose": treatment.maximum_dose,
        "safety_notes": treatment.safety_notes,
        "source_page": treatment.source_page,
        "reference_title": book.title if book else "Unknown reference",
        "reference_edition": book.edition if book else None,
        "reference_year": book.publication_year if book else None,
        "potentially_outdated": book.potentially_outdated if book else False,
        "verified": treatment.verified,
        "created_at": treatment.created_at,
        "updated_at": treatment.updated_at,
    }


@app.post("/api/clinical-reference/books", response_model=ClinicalBookResponse, status_code=202)
async def upload_clinical_reference_book(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    title: str = Form(min_length=1, max_length=250),
    edition: str | None = Form(default=None, max_length=100),
    publication_year: int | None = Form(default=None, ge=1800, le=2200),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Pharmacist")),
):
    max_bytes = 150 * 1024 * 1024
    storage_dir = reference_storage_directory()
    book_id = uuid.uuid4()
    destination = storage_dir / f"{book_id}.pdf"
    digest = hashlib.sha256()
    uploaded_bytes = 0
    signature = b""
    upload_complete = False
    try:
        with destination.open("wb") as target:
            while chunk := await file.read(1024 * 1024):
                uploaded_bytes += len(chunk)
                if uploaded_bytes > max_bytes:
                    raise HTTPException(status_code=413, detail="PDF exceeds the 150 MB upload limit")
                if len(signature) < 5:
                    signature += chunk[: 5 - len(signature)]
                digest.update(chunk)
                target.write(chunk)
        upload_complete = True
    finally:
        await file.close()
        if not upload_complete:
            destination.unlink(missing_ok=True)

    if signature != b"%PDF-":
        destination.unlink(missing_ok=True)
        raise HTTPException(status_code=415, detail="The uploaded file is not a valid PDF")
    if not title.strip():
        destination.unlink(missing_ok=True)
        raise HTTPException(status_code=422, detail="Reference title cannot be blank")

    content_sha256 = digest.hexdigest()
    existing = (
        db.query(ClinicalReferenceBook)
        .filter(ClinicalReferenceBook.content_sha256 == content_sha256)
        .first()
    )
    if existing:
        destination.unlink(missing_ok=True)
        return clinical_book_response(db, existing)

    original_filename = Path(file.filename or "reference.pdf").name[:255]
    book = ClinicalReferenceBook(
        id=book_id,
        title=title.strip(),
        edition=edition.strip() if edition and edition.strip() else None,
        publication_year=publication_year,
        original_filename=original_filename,
        stored_path=str(destination),
        content_sha256=content_sha256,
        status="queued",
        page_count=0,
        processed_pages=0,
        potentially_outdated=False,
    )
    db.add(book)
    try:
        db.commit()
        db.refresh(book)
    except IntegrityError:
        db.rollback()
        destination.unlink(missing_ok=True)
        existing = (
            db.query(ClinicalReferenceBook)
            .filter(ClinicalReferenceBook.content_sha256 == content_sha256)
            .first()
        )
        if not existing:
            raise
        book = existing
    if book.id == book_id and book.status == "queued":
        background_tasks.add_task(process_clinical_reference_book, str(book.id))
    return clinical_book_response(db, book)


@app.get("/api/clinical-reference/books", response_model=list[ClinicalBookResponse])
def list_clinical_reference_books(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Pharmacist")),
):
    books = db.query(ClinicalReferenceBook).order_by(ClinicalReferenceBook.created_at.desc()).all()
    return [clinical_book_response(db, book) for book in books]


@app.patch("/api/clinical-reference/books/{book_id}", response_model=ClinicalBookResponse)
def update_clinical_reference_book(
    book_id: uuid.UUID,
    payload: ClinicalBookUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Pharmacist")),
):
    book = db.get(ClinicalReferenceBook, book_id)
    if not book:
        raise HTTPException(status_code=404, detail="Reference book not found")
    book.potentially_outdated = payload.potentially_outdated
    db.commit()
    db.refresh(book)
    return clinical_book_response(db, book)


@app.post(
    "/api/clinical-reference/books/{book_id}/retry",
    response_model=ClinicalBookResponse,
    status_code=202,
)
def retry_clinical_reference_processing(
    book_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Pharmacist")),
):
    book = db.get(ClinicalReferenceBook, book_id)
    if not book:
        raise HTTPException(status_code=404, detail="Reference book not found")
    if book.status != "failed":
        raise HTTPException(status_code=409, detail="Only failed reference scans can be retried")
    book.status = "queued"
    book.processed_pages = 0
    book.processing_error = None
    db.commit()
    db.refresh(book)
    background_tasks.add_task(process_clinical_reference_book, str(book.id))
    return clinical_book_response(db, book)


@app.post(
    "/api/clinical-reference/books/{book_id}/rescan",
    response_model=ClinicalBookResponse,
    status_code=202,
)
def rescan_clinical_reference_book(
    book_id: uuid.UUID,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Pharmacist")),
):
    book = db.get(ClinicalReferenceBook, book_id)
    if not book:
        raise HTTPException(status_code=404, detail="Reference book not found")
    if book.status != "needs_review":
        raise HTTPException(
            status_code=409,
            detail="Only completed reference scans can be rescanned",
        )
    book.status = "queued"
    book.processed_pages = 0
    book.processing_error = None
    db.commit()
    db.refresh(book)
    background_tasks.add_task(process_clinical_reference_book, str(book.id))
    return clinical_book_response(db, book)


@app.delete("/api/clinical-reference/books/{book_id}")
def delete_clinical_reference_book(
    book_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Pharmacist")),
):
    book = db.get(ClinicalReferenceBook, book_id)
    if not book:
        raise HTTPException(status_code=404, detail="Reference book not found")
    verified_count = db.query(ClinicalTreatment.id).filter(
        ClinicalTreatment.reference_book_id == book.id,
        ClinicalTreatment.verified.is_(True),
    ).count()
    if verified_count:
        raise HTTPException(
            status_code=409,
            detail="Remove or unverify its published treatments before deleting this book",
        )
    draft_ids = db.query(ClinicalTreatment.id).filter(
        ClinicalTreatment.reference_book_id == book.id
    )
    db.query(ClinicalDiagnosisAlias).filter(
        ClinicalDiagnosisAlias.treatment_id.in_(draft_ids)
    ).delete(synchronize_session=False)
    db.query(ClinicalTreatment).filter(
        ClinicalTreatment.reference_book_id == book.id
    ).delete(synchronize_session=False)
    stored_path = Path(book.stored_path)
    db.delete(book)
    db.commit()
    stored_path.unlink(missing_ok=True)
    return {"deleted": True}


@app.get(
    "/api/clinical-reference/books/{book_id}/treatments",
    response_model=list[ClinicalTreatmentResponse],
)
def list_clinical_reference_treatments(
    book_id: uuid.UUID,
    review_status: str = Query(default="draft", pattern="^(draft|verified|all)$"),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Pharmacist")),
):
    book = db.get(ClinicalReferenceBook, book_id)
    if not book:
        raise HTTPException(status_code=404, detail="Reference book not found")
    query = db.query(ClinicalTreatment).filter(
        ClinicalTreatment.reference_book_id == book_id
    )
    if review_status == "draft":
        query = query.filter(ClinicalTreatment.verified.is_(False))
    elif review_status == "verified":
        query = query.filter(ClinicalTreatment.verified.is_(True))
    treatments = query.order_by(ClinicalTreatment.source_page, ClinicalTreatment.diagnosis).all()
    return [
        clinical_treatment_response(db, treatment, book)
        for treatment in treatments
    ]


@app.post(
    "/api/clinical-reference/treatments",
    response_model=ClinicalTreatmentResponse,
    status_code=201,
)
def create_clinical_reference_treatment(
    payload: ClinicalTreatmentCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Pharmacist")),
):
    book = db.get(ClinicalReferenceBook, payload.reference_book_id)
    if not book:
        raise HTTPException(status_code=404, detail="Reference book not found")
    if not payload.diagnosis.strip() or not payload.generic_name.strip():
        raise HTTPException(status_code=422, detail="Diagnosis and generic medication name cannot be blank")
    values = payload.model_dump()
    treatment = ClinicalTreatment(
        reference_book_id=payload.reference_book_id,
        diagnosis=payload.diagnosis.strip(),
        normalized_diagnosis=normalize_diagnosis(payload.diagnosis),
        generic_name=payload.generic_name.strip(),
        brand_name=payload.brand_name,
        strength=payload.strength,
        dose=payload.dose,
        route=payload.route,
        frequency=payload.frequency,
        duration=payload.duration,
        patient_category=payload.patient_category,
        weight_based_dose=payload.weight_based_dose,
        treatment_option=payload.treatment_option,
        maximum_dose=payload.maximum_dose,
        safety_notes=payload.safety_notes,
        source_page=payload.source_page,
        verified=payload.verified,
        dedupe_key=treatment_dedupe_key(values),
    )
    db.add(treatment)
    try:
        db.flush()
        refresh_treatment_aliases(db, treatment, payload.synonyms)
        db.commit()
        db.refresh(treatment)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="An identical diagnosis and regimen already exists for this reference",
        ) from exc
    return clinical_treatment_response(db, treatment, book)


@app.patch(
    "/api/clinical-reference/treatments/{treatment_id}",
    response_model=ClinicalTreatmentResponse,
)
def update_clinical_reference_treatment(
    treatment_id: uuid.UUID,
    payload: ClinicalTreatmentUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Pharmacist")),
):
    treatment = db.get(ClinicalTreatment, treatment_id)
    if not treatment:
        raise HTTPException(status_code=404, detail="Treatment record not found")
    changes = payload.model_dump(exclude_unset=True)
    synonyms = changes.pop("synonyms", None)
    book = db.get(ClinicalReferenceBook, treatment.reference_book_id)
    if changes.get("diagnosis") is not None:
        changes["diagnosis"] = changes["diagnosis"].strip()
        if not changes["diagnosis"]:
            raise HTTPException(status_code=422, detail="Diagnosis cannot be blank")
        changes["normalized_diagnosis"] = normalize_diagnosis(changes["diagnosis"])
    if changes.get("generic_name") is not None:
        changes["generic_name"] = changes["generic_name"].strip()
        if not changes["generic_name"]:
            raise HTTPException(status_code=422, detail="Generic medication name cannot be blank")
    for field, value in changes.items():
        setattr(treatment, field, value)
    if synonyms is not None:
        refresh_treatment_aliases(db, treatment, synonyms)
    treatment.dedupe_key = treatment_dedupe_key(
        {
            "diagnosis": treatment.diagnosis,
            "generic_name": treatment.generic_name,
            "brand_name": treatment.brand_name,
            "strength": treatment.strength,
            "dose": treatment.dose,
            "route": treatment.route,
            "frequency": treatment.frequency,
            "duration": treatment.duration,
            "patient_category": treatment.patient_category,
            "weight_based_dose": treatment.weight_based_dose,
            "treatment_option": treatment.treatment_option,
            "maximum_dose": treatment.maximum_dose,
            "safety_notes": treatment.safety_notes,
        }
    )
    try:
        db.commit()
        db.refresh(treatment)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="An identical diagnosis and regimen already exists for this reference",
        ) from exc
    return clinical_treatment_response(db, treatment, book)


@app.delete("/api/clinical-reference/treatments/{treatment_id}")
def delete_clinical_reference_treatment(
    treatment_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Pharmacist")),
):
    treatment = db.get(ClinicalTreatment, treatment_id)
    if not treatment:
        raise HTTPException(status_code=404, detail="Treatment record not found")
    db.query(ClinicalDiagnosisAlias).filter(
        ClinicalDiagnosisAlias.treatment_id == treatment.id
    ).delete(synchronize_session=False)
    db.delete(treatment)
    db.commit()
    return {"deleted": True}


@app.get(
    "/api/clinical-reference/search",
    response_model=list[ClinicalTreatmentResponse],
)
def search_clinical_reference_treatments(
    q: str = Query(min_length=1, max_length=250),
    category: str = Query(default="all", pattern="^(adult|pediatric|pregnancy|all)$"),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Pharmacist")),
):
    normalized = normalize_diagnosis(q)
    if not normalized:
        return []
    escaped = normalized.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    partial_pattern = f"%{escaped}%"
    alias_ids = db.query(ClinicalDiagnosisAlias.treatment_id).filter(
        ClinicalDiagnosisAlias.normalized_name.like(partial_pattern, escape="\\")
    )
    query = (
        db.query(ClinicalTreatment, ClinicalReferenceBook)
        .join(ClinicalReferenceBook, ClinicalTreatment.reference_book_id == ClinicalReferenceBook.id)
        .filter(
            ClinicalTreatment.verified.is_(True),
            or_(
                ClinicalTreatment.normalized_diagnosis == normalized,
                ClinicalTreatment.normalized_diagnosis.like(partial_pattern, escape="\\"),
                ClinicalTreatment.id.in_(alias_ids),
            ),
        )
    )
    if category != "all":
        query = query.filter(ClinicalTreatment.patient_category == category)
    rows = (
        query.order_by(
            ClinicalReferenceBook.publication_year.desc().nullslast(),
            ClinicalReferenceBook.created_at.desc(),
            ClinicalTreatment.treatment_option,
        )
        .limit(100)
        .all()
    )
    aliases_by_treatment: dict[uuid.UUID, list[str]] = {}
    if rows:
        treatment_ids = [treatment.id for treatment, _ in rows]
        alias_rows = (
            db.query(ClinicalDiagnosisAlias.treatment_id, ClinicalDiagnosisAlias.name)
            .filter(ClinicalDiagnosisAlias.treatment_id.in_(treatment_ids))
            .order_by(ClinicalDiagnosisAlias.name)
            .all()
        )
        for treatment_id, name in alias_rows:
            aliases_by_treatment.setdefault(treatment_id, []).append(name)
    return [
        clinical_treatment_response(
            db,
            treatment,
            book,
            aliases_by_treatment.get(treatment.id, []),
        )
        for treatment, book in rows
    ]


@app.get("/api/clinical-reference/treatments/{treatment_id}/export.pdf")
def export_clinical_reference_treatment_pdf(
    treatment_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Pharmacist")),
):
    treatment = db.get(ClinicalTreatment, treatment_id)
    if not treatment or not treatment.verified:
        raise HTTPException(status_code=404, detail="Verified treatment record not found")
    book = db.get(ClinicalReferenceBook, treatment.reference_book_id)
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    output = BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=A4,
        rightMargin=20 * mm,
        leftMargin=20 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title="Clinical Treatment Reference",
    )
    styles = getSampleStyleSheet()
    font_directory = Path(os.environ.get("WINDIR", "C:\\Windows")) / "Fonts"
    regular_font_path = font_directory / "times.ttf"
    bold_font_path = font_directory / "timesbd.ttf"
    if regular_font_path.is_file() and bold_font_path.is_file():
        regular_font = "ClinicalTimesNewRoman"
        bold_font = "ClinicalTimesNewRoman-Bold"
        if regular_font not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(regular_font, str(regular_font_path)))
        if bold_font not in pdfmetrics.getRegisteredFontNames():
            pdfmetrics.registerFont(TTFont(bold_font, str(bold_font_path)))
        pdfmetrics.registerFontFamily(
            regular_font,
            normal=regular_font,
            bold=bold_font,
            italic=regular_font,
            boldItalic=bold_font,
        )
    else:
        regular_font = "Times-Roman"
        bold_font = "Times-Bold"
    styles["Title"].fontName = bold_font
    body_style = ParagraphStyle(
        "ClinicalReferenceBody",
        parent=styles["BodyText"],
        fontName=regular_font,
        leading=16,
    )
    escape = lambda value: str(value or "Not specified in reference").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    story = [
        Paragraph("CLINICAL TREATMENT REFERENCE", styles["Title"]),
        Spacer(1, 8),
        Paragraph(
            "<b>Clinical reference only — not an authorized prescription. "
            "Pharmacist verification required.</b>",
            body_style,
        ),
        Spacer(1, 12),
        Paragraph(f"<b>Diagnosis:</b> {escape(treatment.diagnosis)}", body_style),
        Spacer(1, 8),
    ]
    fields = [
        ("Medication", " ".join(filter(None, (treatment.generic_name, treatment.strength)))),
        ("Brand", treatment.brand_name),
        ("Treatment option", treatment.treatment_option),
        ("Dose", treatment.dose),
        ("Route", treatment.route),
        ("Frequency", treatment.frequency),
        ("Duration", treatment.duration),
        ("Patient category", treatment.patient_category),
        ("Weight-based dose", treatment.weight_based_dose),
        ("Maximum dose", treatment.maximum_dose),
        ("Safety note", treatment.safety_notes),
    ]
    table = Table(
        [[Paragraph(f"<b>{escape(label)}</b>", body_style), Paragraph(escape(value), body_style)]
         for label, value in fields],
        colWidths=[42 * mm, 125 * mm],
    )
    table.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BACKGROUND", (0, 0), (0, -1), colors.whitesmoke),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.extend([
        table,
        Spacer(1, 12),
        Paragraph(
            f"<b>Reference:</b> {escape(book.title if book else '')}; "
            f"{escape(book.edition if book else '')}; page {treatment.source_page}.",
            body_style,
        ),
        Paragraph(
            f"Publication year: {escape(book.publication_year if book else None)}. "
            f"{'Marked potentially outdated.' if book and book.potentially_outdated else ''}",
            body_style,
        ),
    ])
    document.build(story)
    output.seek(0)
    return StreamingResponse(
        output,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="clinical-reference-{treatment.id}.pdf"'},
    )


@app.get("/api/sync/status")
def sync_status(db: Session = Depends(get_db)):
    operations = db.query(SyncOperation).all()
    counts = {"applied": 0, "pending": 0, "failed": 0, "conflict": 0}
    latest_at = None
    for operation in operations:
        state = operation.status if operation.status in counts else "failed"
        counts[state] += 1
        if latest_at is None or operation.created_at > latest_at:
            latest_at = operation.created_at
    return {
        "online": None,
        "configured": bool(settings.cloud_sync_url),
        "total": len(operations),
        "counts": counts,
        "last_activity": latest_at.isoformat() if latest_at else None,
        "health": "healthy" if counts["failed"] == 0 and counts["conflict"] == 0 else "attention",
    }


@app.post("/api/sync/operations/{operation_id}/retry", response_model=SyncOperationResponse)
def retry_sync_operation(operation_id: str, db: Session = Depends(get_db)):
    import uuid

    try:
        parsed_id = uuid.UUID(operation_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Sync operation not found") from exc
    operation = db.get(SyncOperation, parsed_id)
    if not operation:
        raise HTTPException(status_code=404, detail="Sync operation not found")
    if operation.status == "applied":
        return operation
    operation.retry_count = (operation.retry_count or 0) + 1
    operation.status = "applied"
    operation.last_error = None
    operation.conflict_details = None
    operation.applied_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(operation)
    return operation


@app.post("/api/sync/operations/{operation_id}/conflict", response_model=SyncOperationResponse)
def mark_sync_conflict(operation_id: str, details: dict, db: Session = Depends(get_db)):
    import uuid

    try:
        parsed_id = uuid.UUID(operation_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Sync operation not found") from exc
    operation = db.get(SyncOperation, parsed_id)
    if not operation:
        raise HTTPException(status_code=404, detail="Sync operation not found")
    operation.status = "conflict"
    operation.conflict_details = json.dumps(details, sort_keys=True)
    operation.last_error = "Posted data conflicts require administrator resolution"
    db.commit()
    db.refresh(operation)
    return operation


def execute_auto_sync(db: Session) -> dict:
    if not settings.cloud_sync_url:
        schedule = db.query(SyncSchedule).first()
        if schedule:
            schedule.last_run_at = datetime.now(timezone.utc)
            schedule.last_run_status = "not_configured"
            db.commit()
        return {
            "status": "not_configured",
            "sent": 0,
            "failed": 0,
            "message": "Cloud sync destination is not configured",
        }

    pending = db.query(SyncOperation).filter(
        SyncOperation.status.in_(["pending", "failed", "conflict"])
    ).all()
    sent = 0
    failed = 0

    with httpx.Client(timeout=30.0) as client:
        for operation in pending:
            try:
                response = client.post(
                    settings.cloud_sync_url,
                    headers={
                        "Authorization": f"Bearer {settings.cloud_sync_api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "idempotency_key": operation.idempotency_key,
                        "entity_type": operation.entity_type,
                        "entity_id": operation.entity_id,
                        "operation": operation.operation,
                        "payload_hash": operation.payload_hash,
                    },
                )
                response.raise_for_status()
                operation.status = "applied"
                operation.retry_count = (operation.retry_count or 0) + 1
                operation.last_error = None
                operation.conflict_details = None
                operation.applied_at = datetime.now(timezone.utc)
                sent += 1
            except httpx.HTTPError as exc:
                operation.status = "failed"
                operation.retry_count = (operation.retry_count or 0) + 1
                operation.last_error = str(exc)[:500]
                failed += 1

    schedule = db.query(SyncSchedule).first()
    if schedule:
        schedule.last_run_at = datetime.now(timezone.utc)
        schedule.last_run_status = "completed" if failed == 0 else "completed_with_errors"
    db.commit()
    return {"status": "completed", "sent": sent, "failed": failed}


@app.post("/api/sync/auto-sync-all")
def auto_sync_all(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Owner / Administrator")),
):
    result = execute_auto_sync(db)
    result["started_by"] = user.username if user else "scheduler"
    return result


@app.get("/api/sync/schedule")
def get_sync_schedule(db: Session = Depends(get_db)):
    schedule = db.query(SyncSchedule).first()
    if not schedule:
        schedule = SyncSchedule(
            enabled=False,
            scheduled_time="02:00",
            timezone_name="Asia/Riyadh",
        )
        db.add(schedule)
        db.commit()
        db.refresh(schedule)
    return {
        "enabled": schedule.enabled,
        "scheduled_time": schedule.scheduled_time,
        "timezone_name": schedule.timezone_name,
        "last_run_at": schedule.last_run_at.isoformat() if schedule.last_run_at else None,
        "last_run_status": schedule.last_run_status,
    }


@app.put("/api/sync/schedule")
def update_sync_schedule(
    enabled: bool = Query(default=False),
    scheduled_time: str = Query(default="02:00", pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$"),
    timezone_name: str = Query(default="Asia/Riyadh", max_length=100),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Manager", "Owner / Administrator")),
):
    schedule = db.query(SyncSchedule).first()
    if not schedule:
        schedule = SyncSchedule()
        db.add(schedule)
    schedule.enabled = enabled
    schedule.scheduled_time = scheduled_time
    schedule.timezone_name = timezone_name
    db.commit()
    db.refresh(schedule)
    configure_sync_scheduler()
    return {
        "enabled": schedule.enabled,
        "scheduled_time": schedule.scheduled_time,
        "timezone_name": schedule.timezone_name,
        "last_run_at": schedule.last_run_at.isoformat() if schedule.last_run_at else None,
        "last_run_status": schedule.last_run_status,
        "updated_by": user.username if user else "unknown",
    }


password_hasher = PasswordHasher()


@app.post("/api/auth/register", status_code=status.HTTP_201_CREATED)
def register_user(payload: RegisterUserCreate, db: Session = Depends(get_db)):
    normalized_username = payload.username.strip()
    existing = db.query(User).filter(func.lower(User.username) == normalized_username.lower()).first()
    if existing:
        raise HTTPException(status_code=409, detail="Username already exists")

    user = User(
        username=normalized_username,
        display_name=payload.display_name.strip(),
        password_hash=password_hasher.hash(payload.password),
        is_active=True,
    )
    db.add(user)
    db.flush()

    if db.query(User).count() == 1:
        owner_role = db.query(Role).filter(Role.name == "Owner / Administrator").first()
        if not owner_role:
            owner_role = Role(
                name="Owner / Administrator",
                description="Full administrative access",
            )
            db.add(owner_role)
            db.flush()
        db.add(UserRole(user_id=user.id, role_id=owner_role.id))

    db.commit()
    db.refresh(user)
    return {"id": str(user.id), "username": user.username, "display_name": user.display_name}


@app.post("/api/auth/login", response_model=LoginResponse)
def login(payload: LoginCreate, db: Session = Depends(get_db)):
    normalized_username = payload.username.strip()
    user = db.query(User).filter(func.lower(User.username) == normalized_username.lower()).first()
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="Invalid username or password")

    try:
        password_hasher.verify(user.password_hash, payload.password)
    except VerifyMismatchError as exc:
        raise HTTPException(status_code=401, detail="Invalid username or password") from exc

    expires = datetime.now(timezone.utc) + timedelta(minutes=settings.auth_token_minutes)
    token = jwt.encode(
        {
            "sub": str(user.id),
            "username": user.username,
            "exp": expires,
            "iat": datetime.now(timezone.utc),
        },
        settings.auth_secret,
        algorithm="HS256",
    )
    return LoginResponse(
        access_token=token,
        expires_in_minutes=settings.auth_token_minutes,
    )


def get_current_user(
    authorization: str = Header(default="", alias="Authorization"),
    db: Session = Depends(get_db),
) -> User:
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Bearer authentication required")
    token = authorization.removeprefix("Bearer ").strip()
    try:
        claims = jwt.decode(token, settings.auth_secret, algorithms=["HS256"])
        user = db.get(User, uuid.UUID(claims["sub"]))
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired token") from exc
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="Invalid or inactive user")
    return user


@app.get("/api/auth/me")
def get_authenticated_user(user: User = Depends(get_current_user)):
    return {
        "id": str(user.id),
        "username": user.username,
        "display_name": user.display_name,
    }


@app.get("/api/auth/roles")
def list_roles(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Owner / Administrator")),
):
    return [
        {"id": str(role.id), "name": role.name, "description": role.description}
        for role in db.query(Role).order_by(Role.name.asc()).all()
    ]


@app.post("/api/auth/users/{user_id}/roles")
def assign_user_role(
    user_id: str,
    role_name: str = Query(min_length=1, max_length=100),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("Owner / Administrator")),
):
    import uuid

    try:
        target_id = uuid.UUID(user_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="User not found") from exc

    target = db.get(User, target_id)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    role = db.query(Role).filter(Role.name == role_name).first()
    if not role:
        role = Role(name=role_name, description=f"SKEMTRON {role_name} role")
        db.add(role)
        db.flush()

    existing = db.query(UserRole).filter(
        UserRole.user_id == target.id,
        UserRole.role_id == role.id,
    ).first()
    if not existing:
        db.add(UserRole(user_id=target.id, role_id=role.id))
        db.commit()
    return {"user_id": str(target.id), "role": role.name}


def derive_backup_key(passphrase: str, salt: bytes) -> bytes:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=600_000,
    )
    return kdf.derive(passphrase.encode("utf-8"))


@app.post("/api/backups/encrypted")
def create_encrypted_backup(
    passphrase: str = Query(min_length=12, max_length=200),
    name_suffix: str = Query(default="", max_length=80),
    user: User = Depends(get_current_user),
):
    if engine.url.get_backend_name() != "sqlite":
        raise HTTPException(status_code=501, detail="Encrypted file backups currently require SQLite")
    backup_dir = get_backup_directory()
    now = datetime.now(timezone.utc)
    day = now.day
    if 10 <= day % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
    date_label = now.strftime(f"%A, {day}{suffix} %b %Y")
    safe_suffix = re.sub(r"[^A-Za-z0-9_-]+", "-", name_suffix.strip()).strip("-")
    backup_name = date_label
    if safe_suffix:
        backup_name = f"{date_label} - {safe_suffix}"
    raw_path = backup_dir / f"{backup_name}.db"
    archive_path = backup_dir / f"{backup_name}.zip"
    database_path = Path(engine.url.database or "data/skemtron.db")
    try:
        source = sqlite3.connect(database_path)
        destination = sqlite3.connect(raw_path)
        try:
            source.backup(destination)
        finally:
            destination.close()
            source.close()
        with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.write(raw_path, "database.sqlite")
            with SessionLocal() as db:
                books = db.query(ClinicalReferenceBook).all()
                archived_names = set()
                for book in books:
                    source_path = Path(book.stored_path)
                    if not source_path.is_file():
                        raise HTTPException(
                            status_code=500,
                            detail=f"Reference PDF is missing from storage: {book.original_filename}",
                        )
                    archive_name = f"clinical-references/{source_path.name}"
                    if archive_name in archived_names or source_path.suffix.lower() != ".pdf":
                        raise HTTPException(
                            status_code=500,
                            detail="A clinical reference file has an invalid or duplicate stored name",
                        )
                    archived_names.add(archive_name)
                    archive.write(source_path, archive_name)
        raw = archive_path.read_bytes()
    finally:
        raw_path.unlink(missing_ok=True)
        archive_path.unlink(missing_ok=True)
    gc.collect()

    salt = secrets.token_bytes(16)
    nonce = secrets.token_bytes(12)
    encrypted = AESGCM(derive_backup_key(passphrase, salt)).encrypt(nonce, raw, None)
    package = b"SKEMTRON2" + salt + nonce + encrypted
    if len(package) > 512 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Encrypted backup exceeds the 512 MB package limit")

    filename = f"{backup_name}.skemtron"
    output_path = backup_dir / filename
    output_path.write_bytes(package)
    return {
        "filename": filename,
        "size_bytes": len(package),
        "created_by": user.username,
    }


@app.get("/api/backups")
def list_encrypted_backups(user: User = Depends(get_current_user)):
    backup_paths = {
        path.resolve()
        for directory in get_backup_directories()
        for path in directory.glob("*.skemtron")
    }
    return [
        {
            "filename": path.name,
            "size_bytes": path.stat().st_size,
            "created_at": datetime.fromtimestamp(
                path.stat().st_mtime,
                tz=timezone.utc,
            ).isoformat(),
        }
        for path in sorted(backup_paths, key=lambda item: item.stat().st_mtime, reverse=True)
    ]


@app.get("/api/backups/{filename}")
def download_encrypted_backup(
    filename: str,
    user: User = Depends(get_current_user),
):
    if not filename.endswith(".skemtron") or "/" in filename or "\\" in filename:
        raise HTTPException(status_code=404, detail="Backup not found")
    backup_path = next(
        (directory / filename for directory in get_backup_directories() if (directory / filename).is_file()),
        None,
    )
    if not backup_path:
        raise HTTPException(status_code=404, detail="Backup not found")
    return FileResponse(
        backup_path,
        media_type="application/octet-stream",
        filename=filename,
    )


@app.post("/api/backups/restore")
async def restore_encrypted_backup(
    file: UploadFile = File(...),
    passphrase: str = Header(..., alias="X-Backup-Passphrase"),
    user: User = Depends(get_current_user),
):
    if not passphrase or len(passphrase) < 12:
        raise HTTPException(status_code=400, detail="Passphrase is too short")

    max_package_bytes = 512 * 1024 * 1024
    package = await file.read(max_package_bytes + 1)
    if len(package) > max_package_bytes:
        raise HTTPException(status_code=413, detail="Encrypted backup exceeds the 512 MB restore limit")
    if package.startswith(b"SKEMTRON2"):
        package_version = b"SKEMTRON2"
    elif package.startswith(b"SKEMTRON1"):
        package_version = b"SKEMTRON1"
    else:
        raise HTTPException(status_code=400, detail="Unrecognized encrypted backup")

    payload = package[len(package_version):]
    if len(payload) < 28:
        raise HTTPException(status_code=400, detail="Incomplete encrypted backup")
    salt, nonce, encrypted = payload[:16], payload[16:28], payload[28:]

    try:
        raw = AESGCM(derive_backup_key(passphrase, salt)).decrypt(nonce, encrypted, None)
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid passphrase or corrupted backup") from exc

    backup_dir = get_backup_directory()
    with tempfile.TemporaryDirectory(prefix="skemtron-restore-", dir=backup_dir) as temporary_directory:
        staging = Path(temporary_directory)
        verification_path = staging / "restore-verification.db"
        staged_references = staging / "clinical-references"
        if package_version == b"SKEMTRON1":
            verification_path.write_bytes(raw)
        else:
            try:
                with zipfile.ZipFile(BytesIO(raw)) as archive:
                    members = archive.infolist()
                    if sum(member.file_size for member in members) > 1024 * 1024 * 1024:
                        raise HTTPException(status_code=413, detail="Backup contents exceed the 1 GB restore limit")
                    database_member = None
                    reference_members = []
                    seen_names = set()
                    for member in members:
                        if member.is_dir():
                            continue
                        member_path = PurePosixPath(member.filename)
                        if (
                            member.filename in seen_names
                            or member_path.is_absolute()
                            or ".." in member_path.parts
                            or member.external_attr >> 16 & 0o170000 == stat.S_IFLNK
                            or member.flag_bits & 0x1
                        ):
                            raise HTTPException(status_code=400, detail="Backup contains an invalid archive path")
                        seen_names.add(member.filename)
                        if member.filename == "database.sqlite":
                            database_member = member
                        elif (
                            len(member_path.parts) == 2
                            and member_path.parts[0] == "clinical-references"
                            and member_path.suffix.lower() == ".pdf"
                        ):
                            reference_members.append(member)
                        else:
                            raise HTTPException(status_code=400, detail="Backup contains an unsupported archive entry")
                    if database_member is None:
                        raise HTTPException(status_code=400, detail="Backup does not contain its database")
                    with archive.open(database_member) as source, verification_path.open("wb") as target:
                        shutil.copyfileobj(source, target)
                    for member in reference_members:
                        staged_references.mkdir(parents=True, exist_ok=True)
                        target_path = staged_references / PurePosixPath(member.filename).name
                        with archive.open(member) as source, target_path.open("wb") as target:
                            shutil.copyfileobj(source, target)
                        with target_path.open("rb") as source:
                            if source.read(5) != b"%PDF-":
                                raise HTTPException(status_code=400, detail="Backup contains an invalid reference PDF")
            except zipfile.BadZipFile as exc:
                raise HTTPException(status_code=400, detail="Backup archive is corrupted") from exc
            except (KeyError, OSError, ValueError) as exc:
                raise HTTPException(status_code=400, detail="Backup archive could not be read") from exc

        try:
            with sqlite3.connect(verification_path) as verification:
                integrity = verification.execute("PRAGMA integrity_check").fetchone()
                if not integrity or integrity[0] != "ok":
                    raise sqlite3.DatabaseError("SQLite integrity check failed")
        except sqlite3.DatabaseError as exc:
            raise HTTPException(status_code=400, detail="Backup database integrity check failed") from exc

        if staged_references.is_dir():
            reference_directory = reference_storage_directory()
            for source_path in staged_references.iterdir():
                shutil.copy2(source_path, reference_directory / source_path.name)
        engine.dispose()
        destination = Path(engine.url.database or "data/skemtron.db")
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(verification_path, destination)
    return {"status": "restored", "restored_by": user.username}


def extract_invoice_text(source_path: str) -> str:
    if Path(source_path).suffix.lower() != ".pdf":
        return pytesseract.image_to_string(source_path)

    try:
        document = pdfium.PdfDocument(source_path)
    except pdfium.PdfiumError as exc:
        raise HTTPException(status_code=400, detail="The uploaded PDF could not be read") from exc

    try:
        if len(document) > 20:
            raise HTTPException(status_code=413, detail="PDF invoices are limited to 20 pages")
        page_text = []
        for page in document:
            bitmap = None
            image = None
            try:
                bitmap = page.render(scale=2)
                image = bitmap.to_pil()
                page_text.append(pytesseract.image_to_string(image))
            finally:
                if image is not None:
                    image.close()
                if bitmap is not None:
                    bitmap.close()
                page.close()
        return "\n".join(page_text)
    except pdfium.PdfiumError as exc:
        raise HTTPException(status_code=400, detail="The uploaded PDF could not be read") from exc
    finally:
        document.close()


@app.post("/api/ocr/invoice")
async def recognize_invoice(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
):
    content = await file.read(15 * 1024 * 1024)
    if not content:
        raise HTTPException(status_code=400, detail="The uploaded file is empty")

    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in {".png", ".jpg", ".jpeg", ".pdf", ".tif", ".tiff"}:
        raise HTTPException(status_code=415, detail="Unsupported invoice file type")

    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as source:
        source.write(content)
        source_path = source.name

    try:
        text = extract_invoice_text(source_path)
    except HTTPException:
        raise
    except pytesseract.pytesseract.TesseractNotFoundError as exc:
        raise HTTPException(
            status_code=503,
            detail="Tesseract OCR engine is not installed",
        ) from exc
    finally:
        Path(source_path).unlink(missing_ok=True)

    return {
        "filename": file.filename,
        "text": text.strip(),
        "recognized_by": user.username,
    }


sync_scheduler = BackgroundScheduler(timezone="UTC")


def scheduled_auto_sync():
    with SessionLocal() as db:
        execute_auto_sync(db)


def configure_sync_scheduler():
    sync_scheduler.remove_all_jobs()
    with SessionLocal() as db:
        schedule = db.query(SyncSchedule).first()
    if not schedule or not schedule.enabled:
        if sync_scheduler.running:
            sync_scheduler.pause()
        return

    try:
        hour, minute = (int(value) for value in schedule.scheduled_time.split(":"))
        sync_scheduler.add_job(
            scheduled_auto_sync,
            trigger=CronTrigger(
                hour=hour,
                minute=minute,
                timezone=schedule.timezone_name,
            ),
            id="skemtron-daily-auto-sync",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        if not sync_scheduler.running:
            sync_scheduler.start(paused=False)
        else:
            sync_scheduler.resume()
    except Exception:
        if sync_scheduler.running:
            sync_scheduler.pause()


configure_sync_scheduler()
