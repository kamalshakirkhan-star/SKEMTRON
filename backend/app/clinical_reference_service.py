import hashlib
import json
import re
import subprocess
import unicodedata
import uuid
from pathlib import Path

import pypdfium2 as pdfium
import pytesseract
from app.database import SessionLocal, engine, get_storage_directory
from app.models import (
    ClinicalDiagnosisAlias,
    ClinicalReferenceBook,
    ClinicalTreatment,
)

MAX_PDF_PAGES = 2_000
OCR_TEXT_THRESHOLD = 40

TEXTBOOK_MEDICATIONS = {
    name.casefold(): name
    for name in (
        "Acitretin",
        "Adapalene",
        "Acyclovir",
        "Amoxicillin",
        "Azathioprine",
        "Bexarotene",
        "Betamethasone",
        "Bupivacaine",
        "Calcipotriol",
        "Ceftriaxone",
        "Cephalexin",
        "Cetirizine",
        "Clindamycin",
        "Clobetasol",
        "Colchicine",
        "Cyclosporine",
        "Dapsone",
        "Dexamethasone",
        "Diphenhydramine",
        "Doxycycline",
        "Doxepin",
        "Dupilumab",
        "Fluconazole",
        "Fluorouracil",
        "Gabapentin",
        "Hydrocortisone",
        "Hydroquinone",
        "Hydroxychloroquine",
        "Ivermectin",
        "Imiquimod",
        "Ingenol mebutate",
        "Itraconazole",
        "Ketoconazole",
        "Lidocaine",
        "Loratadine",
        "Methotrexate",
        "Minocycline",
        "Minoxidil",
        "Mupirocin",
        "Mycophenolate",
        "Nicotinamide",
        "Omalizumab",
        "Paroxetine",
        "Permethrin",
        "Pimecrolimus",
        "Prednisolone",
        "Prednisone",
        "Rifampin",
        "Spironolactone",
        "Tacrolimus",
        "Terbinafine",
        "Tretinoin",
        "Triamcinolone",
        "Triamcinolone acetonide",
        "Valacyclovir",
    )
}
_TEXTBOOK_MEDICATION_RE = re.compile(
    r"(?<![A-Za-z0-9])("
    + "|".join(
        re.escape(name)
        for name in sorted(TEXTBOOK_MEDICATIONS, key=len, reverse=True)
    )
    + r")(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_AMOUNT_RE = re.compile(
    r"(?<![\w.])\d+(?:\.\d+)?(?:\s*(?:-|–|to)\s*\d+(?:\.\d+)?)?\s*"
    r"(?:mcg|μg|mg|g|mL|ml|%|IU|units?)"
    r"(?:\s*/\s*(?:kg|mL|ml|day|dose))?",
    re.IGNORECASE,
)
_ROUTE_RE = re.compile(
    r"\b(?:by mouth|orally|oral|intravenously|intravenous|IV|"
    r"intramuscularly|intramuscular|IM|subcutaneously|subcutaneous|SC|"
    r"topically|topical|intralesionally|intralesional|inhaled|inhalation|"
    r"rectally|rectal)\b",
    re.IGNORECASE,
)
_FREQUENCY_RE = re.compile(
    r"\b(?:once|twice|three times|four times)\s+(?:a|per)?\s*(?:daily|day)|"
    r"\bevery\s+\d+(?:\s*[-–]\s*\d+)?\s*(?:hours?|hrs?|days?|weeks?)|"
    r"\b\d+\s+times\s+(?:a|per)\s+day|"
    r"\bonce daily|twice daily|three times daily|four times daily|"
    r"\bdaily|weekly|every other day|as needed|at bedtime|nightly\b",
    re.IGNORECASE,
)
_DURATION_RE = re.compile(
    r"\bfor\s+(?:up to\s+)?\d+(?:\s*[-–]\s*\d+)?\s*"
    r"(?:days?|weeks?|months?|years?)\b",
    re.IGNORECASE,
)
_TREATMENT_CUE_RE = re.compile(
    r"\b(?:treated|treat(?:ment)? with|therapy with|administer(?:ed)?|"
    r"prescrib(?:e|ed)|recommend(?:ed)?|apply|applied|"
    r"used for (?:field )?treatment|treatment includes?|therapy includes?)\b",
    re.IGNORECASE,
)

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


def extract_reference_page(text: str, pdf_page_number: int) -> int:
    page_patterns = (
        r"\b(\d{1,4})\s+CMDT\s+\d{4}\s+Chapter\b",
        r"\bCMDT\s+\d{4}\s+(\d{1,4})\b",
    )
    for pattern in page_patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return int(match.group(1))
    return pdf_page_number


def _normalize_textbook_text(text: str) -> str:
    text = text.replace("\u00ad", "")
    text = re.sub(r"(?<=\d)[?\uFFFD](?=\d)", "-", text)
    text = re.sub(r"(?<=[A-Za-z])[?\uFFFE]\s*(?=[A-Za-z])", "", text)
    text = re.sub(r"(?<=[a-z])-\s*\r?\n\s*(?=[a-z])", "", text)
    return text


def _textbook_heading(line: str) -> tuple[str, str] | None:
    line = re.sub(r"^[?*•]+\s*", "", line).strip().rstrip(":").strip()
    if not line or "CMDT" in line.upper() or line.upper().startswith("CHAPTER "):
        return None
    if line.casefold() in {
        "treatment",
        "treatments",
        "treatment options",
        "treatment and management",
        "management",
        "therapy",
    }:
        return "treatment", ""
    if line.casefold() in {
        "essentials of diagnosis",
        "clinical findings",
        "epidemiology",
        "etiology",
        "pathogenesis",
        "diagnosis",
        "references",
        "selected references",
    }:
        return "stop", ""

    numbered = re.match(r"^\d+[.)]?\s+(.{2,100})$", line)
    if numbered:
        title = numbered.group(1).strip()
        if not re.search(r"[.!?;]$", title) and not re.search(r"\d", title):
            return "diagnosis", title
    if (
        line.isupper()
        and any(char.isalpha() for char in line)
        and 4 <= len(line) <= 100
        and not re.search(r"\d", line)
    ):
        return "section", line
    return None


def _sentence_for_match(text: str, start: int, end: int) -> tuple[str, int, int]:
    def is_boundary(position: int) -> bool:
        if text[position] == "." and position > 0 and position + 1 < len(text):
            return not text[position - 1].isdigit() or not text[position + 1].isdigit()
        return text[position] in ";!?\n"

    left = max(
        (position for position in range(start) if is_boundary(position)),
        default=-1,
    )
    right = next(
        (position for position in range(end, len(text)) if is_boundary(position)),
        len(text),
    )
    return text[left + 1 : right].strip(), left + 1, right


def _nearest_amount(sentence: str, medication_start: int, medication_end: int) -> str | None:
    for amount in _AMOUNT_RE.finditer(sentence):
        if amount.end() <= medication_start:
            between = sentence[amount.end() : medication_start]
        elif medication_end <= amount.start():
            between = sentence[medication_end : amount.start()]
        else:
            return amount.group(0).strip()
        if re.fullmatch(
            r"[\s,():-]*(?:(?:topical|oral|at|of|dose)\s*)?[\s,():-]*",
            between,
            re.IGNORECASE,
        ):
            return amount.group(0).strip()
    return None


def extract_textbook_candidates(
    text: str,
    page_number: int,
    context: dict | None = None,
) -> list[dict]:
    context = context if context is not None else {}
    context.setdefault("ancestors", [])
    context.setdefault("diagnosis", None)
    context.setdefault("aliases", [])
    context.setdefault("in_treatment", False)
    text = _normalize_textbook_text(text)
    blocks: list[tuple[str, str, list[str], bool]] = []
    section_lines: list[str] = []

    def save_section() -> None:
        if section_lines and context["diagnosis"]:
            blocks.append(
                (
                    " ".join(section_lines),
                    context["diagnosis"],
                    list(context["aliases"]),
                    context["in_treatment"],
                )
            )
        section_lines.clear()

    for raw_line in text.splitlines():
        line = raw_line.strip()
        heading = _textbook_heading(line)
        if heading:
            save_section()
            kind, value = heading
            if kind == "treatment":
                context["in_treatment"] = True
            elif kind == "stop":
                context["in_treatment"] = False
            elif kind == "diagnosis":
                context["in_treatment"] = False
                context["diagnosis"] = value
                context["aliases"] = list(context["ancestors"])
                parenthetical = re.search(r"\(([^()]{2,80})\)", value)
                if parenthetical:
                    context["aliases"].append(parenthetical.group(1).strip())
            elif kind == "section":
                upper_value = value.upper()
                context["in_treatment"] = False
                if upper_value == "PIGMENTED NEOPLASMS":
                    context["ancestors"] = [value]
                    context["diagnosis"] = None
                    context["aliases"] = []
                elif "PIGMENTED LESIONS" in upper_value:
                    root = next(
                        (
                            item
                            for item in context["ancestors"]
                            if item.upper() == "PIGMENTED NEOPLASMS"
                        ),
                        None,
                    )
                    context["ancestors"] = ([root] if root else []) + [value]
                    context["diagnosis"] = None
                    context["aliases"] = []
                elif upper_value == "NONPIGMENTED NEOPLASMS":
                    context["ancestors"] = [value]
                    context["diagnosis"] = None
                    context["aliases"] = []
                elif upper_value in {"BENIGN LESIONS", "MALIGNANT & PREMALIGNANT LESIONS"}:
                    root = context["ancestors"][:1]
                    context["ancestors"] = root + [value]
                    context["diagnosis"] = None
                    context["aliases"] = []
                else:
                    context["diagnosis"] = value.title()
                    context["aliases"] = list(context["ancestors"])
            continue
        if context["diagnosis"] and line:
            section_lines.append(line)
    save_section()

    candidates = []
    seen = set()
    for section, diagnosis, aliases, in_treatment in blocks:
        section = re.sub(r"\s+", " ", section)
        has_treatment_cue = in_treatment or bool(_TREATMENT_CUE_RE.search(section))
        for medication_match in _TEXTBOOK_MEDICATION_RE.finditer(section):
            medication = TEXTBOOK_MEDICATIONS[medication_match.group(1).casefold()]
            sentence, sentence_start, _ = _sentence_for_match(
                section, medication_match.start(), medication_match.end()
            )
            local_start = medication_match.start() - sentence_start
            local_end = medication_match.end() - sentence_start
            amount = _nearest_amount(sentence, local_start, local_end)
            if (
                not has_treatment_cue
                and not amount
                and not _AMOUNT_RE.search(sentence)
            ):
                continue
            strength = None
            dose = None
            weight_based_dose = None
            if amount:
                if re.search(r"%|/\s*m[lL]\b", amount, re.IGNORECASE):
                    strength = amount
                else:
                    dose = amount
                if re.search(r"/\s*kg\b", amount, re.IGNORECASE):
                    weight_based_dose = amount
            route_match = _ROUTE_RE.search(sentence)
            frequency_match = _FREQUENCY_RE.search(sentence)
            duration_match = _DURATION_RE.search(sentence)
            patient_category = "unspecified"
            has_adult = bool(re.search(r"\badults?\b", sentence, re.IGNORECASE))
            has_pediatric = bool(
                re.search(r"\b(?:pediatric|paediatric|children|child)\b", sentence, re.IGNORECASE)
            )
            if has_adult != has_pediatric:
                patient_category = "adult" if has_adult else "pediatric"
            option = None
            if re.search(r"\balternative(?:ly)?\b", sentence, re.IGNORECASE):
                option = "alternative treatment"
            elif re.search(r"\bfirst[- ]line\b", sentence, re.IGNORECASE):
                option = "first-line treatment"
            maximum = re.search(
                r"\b(?:maximum|max(?:imum)? daily dose)\s*(?:is|of|:)?\s*"
                + _AMOUNT_RE.pattern,
                sentence,
                re.IGNORECASE,
            )
            values = {
                "diagnosis": diagnosis,
                "generic_name": medication,
                "strength": strength,
                "dose": dose,
                "route": route_match.group(0) if route_match else None,
                "frequency": frequency_match.group(0) if frequency_match else None,
                "duration": duration_match.group(0) if duration_match else None,
                "patient_category": patient_category,
                "weight_based_dose": weight_based_dose,
                "treatment_option": option,
                "maximum_dose": maximum.group(0) if maximum else None,
                "source_page": page_number,
                "synonyms": aliases,
            }
            key = treatment_dedupe_key(values)
            if key not in seen:
                candidates.append(values)
                seen.add(key)
    return candidates


def reference_storage_directory() -> Path:
    database_name = engine.url.database
    if engine.url.get_backend_name() == "sqlite" and database_name not in (None, "", ":memory:"):
        root = Path(database_name).resolve().parent / "clinical-references"
    else:
        root = get_storage_directory() / "clinical-references"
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
            extraction_context = {}
            for page_index in range(page_count):
                page = document[page_index]
                try:
                    text = _extract_page_text(page)
                finally:
                    page.close()
                source_page = extract_reference_page(text, page_index + 1)
                candidates = extract_explicit_candidates(text, source_page)
                candidates.extend(
                    extract_textbook_candidates(
                        text,
                        source_page,
                        context=extraction_context,
                    )
                )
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
