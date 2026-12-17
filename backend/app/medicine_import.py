import re
import struct
import zipfile
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import PurePosixPath
from typing import Any
from xml.etree import ElementTree

import olefile
import xlrd
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException


MAX_FILE_BYTES = 15 * 1024 * 1024
MAX_EXPANDED_BYTES = 40 * 1024 * 1024
MAX_ARCHIVE_FILES = 500
MAX_ROWS = 10_000
MAX_ARCHIVE_DEPTH = 3
SUPPORTED_DOCUMENTS = {".xlsx", ".xls", ".docx", ".doc"}
HEADER_ALIASES = {
    "brand_name": {
        "brand",
        "brandname",
        "tradename",
        "tradeitem",
        "item",
        "itemname",
        "itemdescription",
        "medicine",
        "medicines",
        "medicinename",
        "medication",
        "medicationname",
        "drug",
        "drugname",
        "product",
        "productname",
        "description",
        "name",
    },
    "generic_name": {"generic", "genericname", "nonproprietaryname"},
    "active_ingredient": {"activeingredient", "ingredient", "composition", "molecule", "salt"},
    "strength": {"strength", "dosagestrength"},
    "dosage_form": {"dosageform", "form", "dosage"},
    "pack_size": {"packsize", "pack", "packagesize", "unitsperpack", "quantityperpack"},
    "manufacturer": {"manufacturer", "company", "brandowner"},
}
DEFAULT_COLUMN_ORDER = (
    "brand_name",
    "generic_name",
    "active_ingredient",
    "strength",
    "dosage_form",
    "pack_size",
    "manufacturer",
)


class MedicineFileError(ValueError):
    pass


@dataclass
class MedicineExtraction:
    records: list[dict[str, str | None]] = field(default_factory=list)
    skipped: int = 0
    failures: list[str] = field(default_factory=list)
    files_read: int = 0
    expanded_bytes: int = 0


def _validate_zip(data: bytes, label: str) -> zipfile.ZipFile:
    try:
        archive = zipfile.ZipFile(BytesIO(data))
        entries = archive.infolist()
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        raise MedicineFileError(f"{label} is not a valid, readable archive") from exc
    if len(entries) > MAX_ARCHIVE_FILES:
        archive.close()
        raise MedicineFileError(f"{label} contains too many files")
    expanded_bytes = 0
    for entry in entries:
        path = PurePosixPath(entry.filename)
        if path.is_absolute() or ".." in path.parts or entry.flag_bits & 1:
            archive.close()
            raise MedicineFileError(f"{label} contains an unsafe or encrypted archive entry")
        expanded_bytes += entry.file_size
        if entry.file_size > MAX_EXPANDED_BYTES or (
            entry.compress_size > 0 and entry.file_size / entry.compress_size > 200
        ):
            archive.close()
            raise MedicineFileError(f"{label} contains an archive entry with an unsafe expansion size")
    if expanded_bytes > MAX_EXPANDED_BYTES:
        archive.close()
        raise MedicineFileError(f"{label} expands beyond the 40 MB import limit")
    return archive


def _cell_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _rows_from_xlsx(data: bytes, label: str) -> list[list[str]]:
    archive = _validate_zip(data, label)
    archive.close()
    try:
        workbook = load_workbook(BytesIO(data), read_only=True, data_only=True, keep_links=False)
    except (OSError, ValueError, InvalidFileException, zipfile.BadZipFile) as exc:
        raise MedicineFileError(f"{label} could not be read as an Excel workbook") from exc
    rows: list[list[str]] = []
    try:
        for sheet in workbook.worksheets:
            for row in sheet.iter_rows(values_only=True):
                rows.append([_cell_text(value) for value in row])
                if len(rows) > MAX_ROWS:
                    raise MedicineFileError(f"{label} exceeds the {MAX_ROWS:,}-row import limit")
    finally:
        workbook.close()
    return rows


def _rows_from_xls(data: bytes, label: str) -> list[list[str]]:
    try:
        workbook = xlrd.open_workbook(file_contents=data, on_demand=True)
    except (OSError, ValueError, xlrd.XLRDError, UnicodeDecodeError) as exc:
        raise MedicineFileError(f"{label} could not be read as a legacy Excel workbook") from exc
    rows: list[list[str]] = []
    try:
        for sheet in workbook.sheets():
            for row_index in range(sheet.nrows):
                rows.append([_cell_text(value) for value in sheet.row_values(row_index)])
                if len(rows) > MAX_ROWS:
                    raise MedicineFileError(f"{label} exceeds the {MAX_ROWS:,}-row import limit")
    finally:
        workbook.release_resources()
    return rows


def _rows_from_docx(data: bytes, label: str) -> list[list[str]]:
    archive = _validate_zip(data, label)
    try:
        document_xml = archive.read("word/document.xml")
    except KeyError as exc:
        archive.close()
        raise MedicineFileError(f"{label} does not contain a readable Word document") from exc
    finally:
        archive.close()
    try:
        root = ElementTree.fromstring(document_xml)
    except ElementTree.ParseError as exc:
        raise MedicineFileError(f"{label} contains invalid Word document XML") from exc

    def text_for(element: ElementTree.Element) -> str:
        return "".join(node.text or "" for node in element.iter() if node.tag.endswith("}t")).strip()

    rows: list[list[str]] = []
    for table in (node for node in root.iter() if node.tag.endswith("}tbl")):
        for table_row in (node for node in table if node.tag.endswith("}tr")):
            rows.append(
                [
                    text_for(cell)
                    for cell in table_row
                    if cell.tag.endswith("}tc")
                ]
            )
    if rows:
        return rows
    return [
        [text_for(node)]
        for node in root.iter()
        if node.tag.endswith("}p") and text_for(node)
    ]


def _rows_from_doc(data: bytes, label: str) -> list[list[str]]:
    source = BytesIO(data)
    if not olefile.isOleFile(source):
        raise MedicineFileError(f"{label} is not a valid legacy Word document")
    source.seek(0)
    try:
        document = olefile.OleFileIO(source)
        try:
            if not document.exists("WordDocument"):
                raise MedicineFileError(f"{label} does not contain a readable Word document")
            word_stream = document.openstream("WordDocument").read()
            flags = struct.unpack_from("<H", word_stream, 10)[0]
            csw = struct.unpack_from("<H", word_stream, 32)[0]
            offset = 34 + csw * 2
            cslw = struct.unpack_from("<H", word_stream, offset)[0]
            offset += 2 + cslw * 4
            pair_count = struct.unpack_from("<H", word_stream, offset)[0]
            offset += 2
            if pair_count <= 33:
                raise MedicineFileError(f"{label} has no readable legacy Word text index")
            fc_clx, lcb_clx = struct.unpack_from("<II", word_stream, offset + 33 * 8)
            table_name = "1Table" if flags & 0x0200 else "0Table"
            if not document.exists(table_name):
                raise MedicineFileError(f"{label} is missing its Word text table")
            table_stream = document.openstream(table_name).read()
        finally:
            document.close()
    except MedicineFileError:
        raise
    except (olefile.olefile.OleFileError, OSError, ValueError, struct.error) as exc:
        raise MedicineFileError(f"{label} could not be read as a legacy Word document") from exc

    text = _text_from_word_piece_table(word_stream, table_stream, fc_clx, lcb_clx, label)
    rows = [
        [cell.strip() for cell in line.replace("\x07", "\t").split("\t") if cell.strip()]
        for line in text.splitlines()
        if line.strip()
    ]
    if not rows:
        raise MedicineFileError(f"{label} contains no extractable text")
    return rows


def _text_from_word_piece_table(
    word_stream: bytes,
    table_stream: bytes,
    fc_clx: int,
    lcb_clx: int,
    label: str,
) -> str:
    if lcb_clx < 5 or fc_clx + lcb_clx > len(table_stream):
        raise MedicineFileError(f"{label} contains an invalid Word text table")
    clx = table_stream[fc_clx : fc_clx + lcb_clx]
    cursor = 0
    while cursor < len(clx) and clx[cursor] == 0x01:
        if cursor + 3 > len(clx):
            raise MedicineFileError(f"{label} contains a truncated Word text table")
        cursor += 3 + struct.unpack_from("<H", clx, cursor + 1)[0]
    if cursor + 5 > len(clx) or clx[cursor] != 0x02:
        raise MedicineFileError(f"{label} contains no readable Word text pieces")

    piece_table_length = struct.unpack_from("<I", clx, cursor + 1)[0]
    piece_table_start = cursor + 5
    piece_table_end = piece_table_start + piece_table_length
    if piece_table_end > len(clx) or piece_table_length < 16 or (piece_table_length - 4) % 12:
        raise MedicineFileError(f"{label} contains an invalid Word piece table")
    piece_count = (piece_table_length - 4) // 12
    if piece_count > 100_000:
        raise MedicineFileError(f"{label} contains too many Word text pieces")

    piece_table = clx[piece_table_start:piece_table_end]
    cp_count = piece_count + 1
    cps = struct.unpack_from(f"<{cp_count}I", piece_table)
    pcd_start = cp_count * 4
    text_parts: list[str] = []
    for index in range(piece_count):
        cp_start, cp_end = cps[index], cps[index + 1]
        if cp_end < cp_start:
            raise MedicineFileError(f"{label} contains invalid Word character positions")
        pcd_offset = pcd_start + index * 8
        fc_raw = struct.unpack_from("<I", piece_table, pcd_offset + 2)[0]
        compressed = bool(fc_raw & 0x40000000)
        file_offset = fc_raw & 0x3FFFFFFF
        character_width = 1 if compressed else 2
        if compressed:
            file_offset //= 2
        byte_length = (cp_end - cp_start) * character_width
        if file_offset + byte_length > len(word_stream):
            raise MedicineFileError(f"{label} contains an out-of-range Word text piece")
        encoding = "cp1252" if compressed else "utf-16le"
        text_parts.append(word_stream[file_offset : file_offset + byte_length].decode(encoding, errors="replace"))
    return "".join(text_parts)


def _normalized_header(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.casefold())


def _map_rows(rows: list[list[str]]) -> tuple[list[dict[str, str | None]], int]:
    nonempty_rows = [row for row in rows if any(cell.strip() for cell in row)]
    if not nonempty_rows:
        return [], 0

    header_row_index = None
    header_map: dict[str, int] = {}
    for row_index, candidate in enumerate(nonempty_rows[:25]):
        candidate_map: dict[str, int] = {}
        for index, cell in enumerate(candidate):
            normalized = _normalized_header(cell)
            for field_name, aliases in HEADER_ALIASES.items():
                if normalized in aliases:
                    candidate_map[field_name] = index
                    break
        if "brand_name" in candidate_map:
            header_row_index = row_index
            header_map = candidate_map
            break

    has_header = header_row_index is not None
    if has_header:
        column_map = header_map
        data_rows = nonempty_rows[header_row_index + 1 :]
    else:
        column_count = max(len(row) for row in nonempty_rows)
        column_scores = []
        for column in range(column_count):
            numeric_neighbors = 0
            alpha_count = 0
            longest_alpha_run = 0
            current_alpha_run = 0
            for row in nonempty_rows:
                value = row[column].strip() if column < len(row) else ""
                if value and any(character.isalpha() for character in value):
                    alpha_count += 1
                    current_alpha_run += 1
                    longest_alpha_run = max(longest_alpha_run, current_alpha_run)
                    for neighbor in (column - 1, column + 1):
                        if 0 <= neighbor < len(row) and re.fullmatch(
                            r"[+-]?\d+(?:[.,]\d+)?", row[neighbor].strip()
                        ):
                            numeric_neighbors += 1
                else:
                    current_alpha_run = 0
            column_scores.append((numeric_neighbors, alpha_count, longest_alpha_run, -column))
        brand_column = max(range(column_count), key=lambda column: column_scores[column])
        column_map = {"brand_name": brand_column}
        data_rows = nonempty_rows

    records: list[dict[str, str | None]] = []
    skipped = 0
    for row in data_rows:
        record: dict[str, str | None] = {}
        for field_name, index in column_map.items():
            value = row[index].strip() if index < len(row) else ""
            record[field_name] = value or None
        brand = record.get("brand_name")
        if not brand:
            skipped += 1
            continue
        records.append(
            {
                field_name: (record.get(field_name) or None)
                for field_name in DEFAULT_COLUMN_ORDER
            }
        )
    return records, skipped


def extract_medicines(
    uploads: list[tuple[str, bytes]],
) -> MedicineExtraction:
    result = MedicineExtraction()

    def extract_one(filename: str, data: bytes, depth: int) -> None:
        if len(data) > MAX_FILE_BYTES and depth == 0:
            result.failures.append(f"{filename}: file exceeds the 15 MB upload limit")
            return
        suffix = PurePosixPath(filename.replace("\\", "/")).suffix.lower()
        if suffix == ".zip":
            if depth >= MAX_ARCHIVE_DEPTH:
                result.failures.append(f"{filename}: nested archive depth exceeds the limit")
                return
            try:
                with _validate_zip(data, filename) as archive:
                    for entry in archive.infolist():
                        if entry.is_dir():
                            continue
                        child_suffix = PurePosixPath(entry.filename).suffix.lower()
                        if child_suffix not in SUPPORTED_DOCUMENTS | {".zip"}:
                            result.skipped += 1
                            continue
                        child_data = archive.read(entry)
                        result.expanded_bytes += len(child_data)
                        if result.expanded_bytes > MAX_EXPANDED_BYTES:
                            raise MedicineFileError("Archive content exceeds the 40 MB expanded import limit")
                        extract_one(entry.filename, child_data, depth + 1)
            except (
                MedicineFileError,
                OSError,
                EOFError,
                ValueError,
                RuntimeError,
                zipfile.BadZipFile,
            ) as exc:
                result.failures.append(f"{filename}: {exc}")
            return
        if suffix not in SUPPORTED_DOCUMENTS:
            result.failures.append(f"{filename}: unsupported file format")
            return

        try:
            if suffix == ".xlsx":
                rows = _rows_from_xlsx(data, filename)
            elif suffix == ".xls":
                rows = _rows_from_xls(data, filename)
            elif suffix == ".docx":
                rows = _rows_from_docx(data, filename)
            else:
                rows = _rows_from_doc(data, filename)
            if len(rows) > MAX_ROWS:
                raise MedicineFileError(f"{filename} exceeds the {MAX_ROWS:,}-row import limit")
            records, skipped = _map_rows(rows)
            if not records and skipped:
                result.failures.append(
                    f"{filename}: no medicine names were recognized. Label a column Medicine Name, Brand, Item Name, or Drug Name."
                )
            result.records.extend(records)
            result.skipped += skipped
            result.files_read += 1
        except (
            MedicineFileError,
            OSError,
            EOFError,
            ValueError,
            RuntimeError,
            zipfile.BadZipFile,
            xlrd.XLRDError,
            olefile.olefile.OleFileError,
        ) as exc:
            result.failures.append(f"{filename}: {exc}")

    if not uploads:
        raise MedicineFileError("Select at least one supported medicine file")
    for filename, data in uploads:
        extract_one(filename, data, 0)
    if result.expanded_bytes > MAX_EXPANDED_BYTES:
        raise MedicineFileError("Uploaded archive content exceeds the 40 MB expanded import limit")
    return result
