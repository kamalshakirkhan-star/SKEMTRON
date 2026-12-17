import hashlib
import json
import re
import subprocess
import unicodedata
import uuid
from pathlib import Path

import pypdfium2 as pdfium
import pytesseract
from app.database import SessionLocal, engine
from app.models import (
    ClinicalDiagnosisAlias,
    ClinicalReferenceBook,
    ClinicalTreatment,
)

MAX_PDF_PAGES = 2_000
OCR_TEXT_THRESHOLD = 40

FIELD_LABELS = {
    "diagnosis": re.compile(r"^(?:diagnosis|condition|indication)$", re.IGNORECASE),
    "generic_name": re.compile(
        r"^(?:generic(?: medication)?(?: name)?|medication generic name|drug generic name)$",
        re.IGNORECASE,
    ),
    "brand_name": re.compile(r"^(?:brand|brand name|trade name)$", re.IGNORECASE),
    "strength": re.compile(r"^(?:strength|medication strength)$", re.IGNORECASE),
    "dose": re.compile(r"^(?:dose|dose per administration|dosage)$", re.IGNORECASE),
    "route": re.compile(r"^(?:route|route of administration)$", re.IGNORECASE),
    "frequency": re.compile(r"^(?:frequency|administration frequency)$", re.IGNORECASE),
    "duration": re.compile(r"^(?:duration|treatment duration)$", re.IGNORECASE),
    "patient_category": re.compile(
        r"^(?:patient category|patient population|population|age group)$",
        re.IGNORECASE,
    ),
    "weight_based_dose": re.compile(
        r"^(?:weight based dose|weight-based dose|dose by weight)$",
        re.IGNORECASE,
    ),
    "treatment_option": re.compile(
        r"^(?:treatment option|option|line of treatment|regimen type)$",
        re.IGNORECASE,
    ),
    "maximum_dose": re.compile(r"^(?:maximum dose|max dose|maximum daily dose)$", re.IGNORECASE),
    "safety_notes": re.compile(r"^(?:warning|safety note|contraindication)$", re.IGNORECASE),
    "synonyms": re.compile(r"^(?:synonyms|alternative diagnosis names)$", re.IGNORECASE),
}


def normalize_diagnosis(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(re.sub(r"[^\w\s-]", " ", normalized).split())


def treatment_dedupe_key(values: dict) -> str:
    fields = (
        "diagnosis",
        "generic_name",
        "brand_name",
        "strength",
        "dose",
        "route",
        "frequency",
        "duration",
        "patient_category",
        "weight_based_dose",
        "treatment_option",
        "maximum_dose",
        "safety_notes",
    )
    canonical = {
        field: normalize_diagnosis(str(values.get(field) or ""))
        for field in fields
    }
    return hashlib.sha256(
        json.dumps(canonical, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def _clean_value(value: str) -> str | None:
    value = value.strip().strip(" \t,;|")
    if not value or value.casefold() in {"not specified", "not specified in reference", "n/a"}:
        return None
    return value


def extract_explicit_candidates(text: str, page_number: int) -> list[dict]:
    candidates = []
    current: dict | None = None

    def save_current() -> None:
        if current and current.get("diagnosis") and current.get("generic_name"):
            current["source_page"] = page_number
            current["patient_category"] = current.get("patient_category") or "unspecified"
            candidates.append(current.copy())

    for raw_line in text.splitlines():
        for fragment in re.split(r"[;|]", raw_line):
            match = re.match(r"^\s*([^:=]{1,60})\s*[:=]\s*(.*?)\s*$", fragment)
            if not match:
                continue
            label, raw_value = match.groups()
            field_name = next(
                (name for name, pattern in FIELD_LABELS.items() if pattern.fullmatch(label.strip())),
                None,
            )
            value = _clean_value(raw_value)
            if field_name == "diagnosis":
                save_current()
                current = {"diagnosis": value} if value else None
                continue
            if current is None or field_name is None or value is None:
                continue
            if field_name == "generic_name" and current.get("generic_name"):
                previous = current
                save_current()
                current = {
                    "diagnosis": previous["diagnosis"],
                    "patient_category": previous.get("patient_category", "unspecified"),
                    "synonyms": previous.get("synonyms", []),
                }
            if field_name == "patient_category":
                category = normalize_diagnosis(value)
                if category in {"adult", "adults"}:
                    value = "adult"
                elif category in {"pediatric", "paediatric", "child", "children"}:
                    value = "pediatric"
                elif category in {"pregnancy", "pregnant"}:
                    value = "pregnancy"
                else:
                    value = None
            if field_name == "synonyms":
                current[field_name] = [
                    item.strip() for item in re.split(r"[,/]", value) if item.strip()
                ]
            elif value is not None:
                current[field_name] = value
    save_current()
    field_limits = {
        "diagnosis": 250,
        "generic_name": 250,
        "brand_name": 250,
        "strength": 150,
        "dose": 250,
        "route": 100,
        "frequency": 250,
        "duration": 250,
        "weight_based_dose": 250,
        "treatment_option": 150,
        "maximum_dose": 250,
        "safety_notes": 2000,
    }
    for candidate in candidates:
        for field, limit in field_limits.items():
            if candidate.get(field) and len(candidate[field]) > limit:
                raise ValueError(
                    f"Explicit {field.replace('_', ' ')} on PDF page {page_number} exceeds {limit} characters."
                )
        if len(candidate.get("synonyms", [])) > 30:
            raise ValueError(f"Too many diagnosis synonyms on PDF page {page_number}; the limit is 30.")
        if any(len(synonym) > 250 for synonym in candidate.get("synonyms", [])):
            raise ValueError(f"Diagnosis synonym on PDF page {page_number} exceeds 250 characters.")
    return candidates


def reference_storage_directory() -> Path:
    database_name = engine.url.database
    if engine.url.get_backend_name() == "sqlite" and database_name not in (None, "", ":memory:"):
        root = Path(database_name).resolve().parent / "clinical-references"
    else:
        root = Path("data").resolve() / "clinical-references"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _extract_page_text(page) -> str:
    text_page = page.get_textpage()
    try:
        text = text_page.get_text_range()
    finally:
        text_page.close()
    if len(re.sub(r"\s", "", text)) >= OCR_TEXT_THRESHOLD:
        return text
    bitmap = page.render(scale=2)
    image = bitmap.to_pil()
    try:
        return pytesseract.image_to_string(image)
    finally:
        image.close()
        bitmap.close()


def _store_candidates(db, book: ClinicalReferenceBook, candidates: list[dict]) -> None:
    for candidate in candidates:
        key = treatment_dedupe_key(candidate)
        exists = (
            db.query(ClinicalTreatment.id)
            .filter(
                ClinicalTreatment.reference_book_id == book.id,
                ClinicalTreatment.dedupe_key == key,
            )
            .first()
        )
        if exists:
            continue
        synonyms = candidate.pop("synonyms", [])
        treatment = ClinicalTreatment(
            reference_book_id=book.id,
            diagnosis=candidate["diagnosis"],
            normalized_diagnosis=normalize_diagnosis(candidate["diagnosis"]),
            generic_name=candidate["generic_name"],
            brand_name=candidate.get("brand_name"),
            strength=candidate.get("strength"),
            dose=candidate.get("dose"),
            route=candidate.get("route"),
            frequency=candidate.get("frequency"),
            duration=candidate.get("duration"),
            patient_category=candidate.get("patient_category", "unspecified"),
            weight_based_dose=candidate.get("weight_based_dose"),
            treatment_option=candidate.get("treatment_option"),
            maximum_dose=candidate.get("maximum_dose"),
            safety_notes=candidate.get("safety_notes"),
            source_page=candidate["source_page"],
            verified=False,
            dedupe_key=key,
        )
        db.add(treatment)
        db.flush()
        seen_aliases = set()
        for synonym in synonyms:
            normalized = normalize_diagnosis(synonym)
            if normalized and normalized != treatment.normalized_diagnosis and normalized not in seen_aliases:
                db.add(
                    ClinicalDiagnosisAlias(
                        treatment_id=treatment.id,
                        name=synonym,
                        normalized_name=normalized,
                    )
                )
                seen_aliases.add(normalized)


def process_clinical_reference_book(book_id: str) -> None:
    db = SessionLocal()
    try:
        book = db.get(ClinicalReferenceBook, uuid.UUID(book_id))
        if not book:
            return
        book.status = "processing"
        book.processing_error = None
        db.commit()
        document = None
        try:
            document = pdfium.PdfDocument(book.stored_path)
            page_count = len(document)
            if page_count > MAX_PDF_PAGES:
                raise ValueError(f"PDF has {page_count} pages; the limit is {MAX_PDF_PAGES}.")
            book.page_count = page_count
            db.commit()
            for page_index in range(page_count):
                page = document[page_index]
                try:
                    text = _extract_page_text(page)
                finally:
                    page.close()
                candidates = extract_explicit_candidates(text, page_index + 1)
                _store_candidates(db, book, candidates)
                book.processed_pages = page_index + 1
                if (page_index + 1) % 5 == 0:
                    db.commit()
            book.status = "needs_review"
            book.processing_error = None
            db.commit()
        except (
            OSError,
            RuntimeError,
            ValueError,
            subprocess.SubprocessError,
            pdfium.PdfiumError,
            pytesseract.TesseractError,
        ) as exc:
            book.status = "failed"
            book.processing_error = str(exc)[:1000]
            db.commit()
        finally:
            if document is not None:
                document.close()
    finally:
        db.close()


def refresh_treatment_aliases(db, treatment: ClinicalTreatment, synonyms: list[str]) -> None:
    db.query(ClinicalDiagnosisAlias).filter(
        ClinicalDiagnosisAlias.treatment_id == treatment.id
    ).delete(synchronize_session=False)
    seen = set()
    for synonym in synonyms:
        display_name = synonym.strip()
        normalized = normalize_diagnosis(display_name)
        if normalized and normalized != treatment.normalized_diagnosis and normalized not in seen:
            db.add(
                ClinicalDiagnosisAlias(
                    treatment_id=treatment.id,
                    name=display_name,
                    normalized_name=normalized,
                )
            )
            seen.add(normalized)
