from io import BytesIO
import uuid
import zipfile

from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook

from app.database import SessionLocal
from app.medicine_import import _text_from_word_piece_table
from app.main import app
from app.models import Medicine, PurchaseOrder, PurchaseOrderLine


client = TestClient(app)


def create_medicine(brand_name: str, **fields):
    response = client.post(
        "/api/medicines",
        json={"brand_name": brand_name, **fields},
    )
    assert response.status_code == 201
    return response.json()


def make_catalog_xlsx(brand_name: str) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(
        [
            "Medicine Name",
            "Generic Name",
            "Active Ingredient",
            "Strength",
            "Dosage Form",
            "Pack Size",
            "Manufacturer",
        ]
    )
    sheet.append(
        [
            brand_name,
            "Amoxicillin",
            "Amoxicillin trihydrate",
            "500 mg",
            "Capsule",
            "20 capsules",
            "Health Labs",
        ]
    )
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def make_headerless_purchase_list_xlsx(prefix: str) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["", "SAMA AL DAWA #44 MUSHRIFA JEDDAH", "", ""])
    sheet.append(["", "PURCHASE ORDER 16TH DEC 2026", "", ""])
    sheet.append(["", "1", f"Tab Emanera 20 mg {prefix}", "3"])
    sheet.append(["", "2", f"Cream Avalon Alpha Plus {prefix}", "1"])
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def make_docx(brand_name: str) -> bytes:
    document = f"""<?xml version="1.0" encoding="UTF-8"?>
    <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
      <w:body><w:tbl>
        <w:tr>
          <w:tc><w:p><w:r><w:t>Medicine Name</w:t></w:r></w:p></w:tc>
          <w:tc><w:p><w:r><w:t>Generic Name</w:t></w:r></w:p></w:tc>
          <w:tc><w:p><w:r><w:t>Strength</w:t></w:r></w:p></w:tc>
        </w:tr>
        <w:tr>
          <w:tc><w:p><w:r><w:t>{brand_name}</w:t></w:r></w:p></w:tc>
          <w:tc><w:p><w:r><w:t>Example generic</w:t></w:r></w:p></w:tc>
          <w:tc><w:p><w:r><w:t>10 mg</w:t></w:r></w:p></w:tc>
        </w:tr>
      </w:tbl><w:sectPr/></w:body>
    </w:document>"""
    output = BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", document)
    return output.getvalue()


def make_word_piece_table(text: str, compressed: bool) -> tuple[bytes, bytes, int, int]:
    encoding = "cp1252" if compressed else "utf-16le"
    text_bytes = text.encode(encoding)
    text_offset = 2048
    word_stream = bytearray(text_offset + len(text_bytes))
    word_stream[10:12] = (0x0200).to_bytes(2, "little")
    word_stream[32:34] = (0).to_bytes(2, "little")
    word_stream[34:36] = (0).to_bytes(2, "little")
    word_stream[36:38] = (34).to_bytes(2, "little")
    word_stream[text_offset:] = text_bytes

    fc_raw = text_offset * 2 if compressed else text_offset
    if compressed:
        fc_raw |= 0x40000000
    piece_table = (
        (0).to_bytes(4, "little")
        + len(text).to_bytes(4, "little")
        + b"\0\0"
        + fc_raw.to_bytes(4, "little")
        + b"\0\0"
    )
    clx = b"\x02" + len(piece_table).to_bytes(4, "little") + piece_table
    pair_offset = 38 + 33 * 8
    word_stream[pair_offset : pair_offset + 8] = (
        (0).to_bytes(4, "little") + len(clx).to_bytes(4, "little")
    )
    return bytes(word_stream), clx, 0, len(clx)


def test_medicine_crud_search_and_deduplication():
    medicine = create_medicine(
        "Paracare",
        generic_name="Paracetamol",
        active_ingredient="acetaminophen",
        strength="500 mg",
        dosage_form="Tablet",
        pack_size="20 tablets",
    )
    for term in ("care", "acetam", "PARACETAMOL"):
        result = client.get("/api/medicines", params={"search": term})
        assert result.status_code == 200
        assert medicine["id"] in {row["id"] for row in result.json()}

    duplicate = client.post(
        "/api/medicines",
        json={
            "brand_name": "PARACARE",
            "generic_name": "Paracetamol",
            "active_ingredient": "acetaminophen",
            "strength": "500 mg",
            "dosage_form": "Tablet",
            "pack_size": "20 tablets",
        },
    )
    assert duplicate.status_code == 409

    changed = client.patch(
        f"/api/medicines/{medicine['id']}",
        json={"pack_size": "30 tablets"},
    )
    assert changed.status_code == 200
    assert changed.json()["pack_size"] == "30 tablets"

    database_export = client.get("/api/medicines/export.xlsx")
    assert database_export.status_code == 200
    database_sheet = load_workbook(BytesIO(database_export.content)).active
    assert database_sheet["A1"].value == "Medicine Database"
    assert database_sheet["A3"].value == "Brand name"
    assert database_sheet["A4"].value == "Paracare"
    assert database_sheet["A4"].font.name == "Times New Roman"

    deleted = client.delete(f"/api/medicines/{medicine['id']}")
    assert deleted.status_code == 204
    assert client.get("/api/medicines", params={"search": "Paracare"}).json() == []


def test_legacy_word_piece_table_extracts_compressed_and_unicode_text():
    expected = "Medicine\x07Generic\rParacare\x07Paracetamol"
    for compressed in (True, False):
        word, table, fc_clx, lcb_clx = make_word_piece_table(expected, compressed)
        assert _text_from_word_piece_table(word, table, fc_clx, lcb_clx, "fixture.doc") == expected
    unicode_text = "Medicine\x07Generic\rParacare\x07\u0628\u0627\u0631\u0627\u0633\u064a\u062a\u0627\u0645\u0648\u0644"
    word, table, fc_clx, lcb_clx = make_word_piece_table(unicode_text, compressed=False)
    assert _text_from_word_piece_table(word, table, fc_clx, lcb_clx, "fixture.doc") == unicode_text


def test_purchase_order_drafts_merge_update_and_export_formatted_excel():
    medicine = create_medicine(
        "Long Medicine Name for Spreadsheet Wrapping " + uuid.uuid4().hex[:6],
        generic_name="Generic compound",
        pack_size="12 bottles",
    )
    created = client.post(
        "/api/purchase-orders",
        json={
            "lines": [
                {"medicine_id": medicine["id"], "quantity_packs": 2},
                {"medicine_id": medicine["id"], "quantity_packs": 3},
            ]
        },
    )
    assert created.status_code == 201
    order = created.json()
    assert order["status"] == "draft"
    assert order["total_packs"] == 5
    assert len(order["lines"]) == 1
    assert order["lines"][0]["quantity_packs"] == 5
    assert client.delete(f"/api/medicines/{medicine['id']}").status_code == 409
    excessive_update = client.put(
        f"/api/purchase-orders/{order['id']}",
        json={
            "lines": [
                {"medicine_id": medicine["id"], "quantity_packs": 1_000_000},
                {"medicine_id": medicine["id"], "quantity_packs": 1},
            ]
        },
    )
    assert excessive_update.status_code == 422
    assert client.get(f"/api/purchase-orders/{order['id']}").json()["total_packs"] == 5

    updated = client.put(
        f"/api/purchase-orders/{order['id']}",
        json={"lines": [{"medicine_id": medicine["id"], "quantity_packs": 7}]},
    )
    assert updated.status_code == 200
    assert updated.json()["total_packs"] == 7
    assert client.get(f"/api/purchase-orders/{order['id']}").json()["total_packs"] == 7

    exported = client.get(f"/api/purchase-orders/{order['id']}/export.xlsx")
    assert exported.status_code == 200
    workbook = load_workbook(BytesIO(exported.content))
    sheet = workbook.active
    assert sheet["A1"].value == "Purchase Order"
    assert sheet["A2"].value.startswith("Purchase order number:")
    assert sheet["A4"].value == "S/N"
    assert sheet["B5"].value == medicine["brand_name"]
    assert sheet["D6"].value == "Total packs"
    assert sheet["E6"].value == 7
    assert sheet["A1"].font.name == "Times New Roman"
    assert sheet["A1"].font.sz in (11, 12)
    assert sheet["A4"].font.bold
    assert sheet["B5"].alignment.wrap_text
    assert sheet.column_dimensions["B"].width >= 40

    listed = client.get("/api/purchase-orders")
    assert listed.status_code == 200
    assert any(row["id"] == order["id"] for row in listed.json())

    assert client.delete(f"/api/purchase-orders/{order['id']}").status_code == 204
    assert client.delete(f"/api/medicines/{medicine['id']}").status_code == 204


def test_medicine_import_preview_handles_xlsx_docx_zip_and_duplicates():
    catalog_brand = f"Amoxicillin Long Brand Name That Must Wrap {uuid.uuid4().hex[:8]}"
    docx_brand = f"Docx Medicine {uuid.uuid4().hex[:8]}"
    xlsx = make_catalog_xlsx(catalog_brand)
    preview = client.post(
        "/api/medicines/import/preview",
        files=[("files", ("catalog.xlsx", xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
    )
    assert preview.status_code == 200
    data = preview.json()
    assert len(data["records"]) == 1
    assert data["records"][0]["brand_name"] == catalog_brand
    assert data["records"][0]["active_ingredient"] == "Amoxicillin trihydrate"
    assert data["records"][0]["duplicate"] is False

    imported = client.post("/api/medicines/import", json={"records": data["records"]})
    assert imported.status_code == 200
    assert imported.json()["imported"] == 1

    duplicate_preview = client.post(
        "/api/medicines/import/preview",
        files=[("files", ("catalog.xlsx", xlsx, "application/octet-stream"))],
    )
    assert duplicate_preview.status_code == 200
    assert duplicate_preview.json()["records"][0]["duplicate"] is True
    duplicate_import = client.post(
        "/api/medicines/import",
        json={"records": duplicate_preview.json()["records"]},
    )
    assert duplicate_import.status_code == 200
    assert duplicate_import.json()["duplicates"] == 1
    assert duplicate_import.json()["imported"] == 0

    docx = make_docx(docx_brand)
    docx_preview = client.post(
        "/api/medicines/import/preview",
        files=[("files", ("catalog.docx", docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"))],
    )
    assert docx_preview.status_code == 200
    assert docx_preview.json()["records"][0]["brand_name"] == docx_brand

    zipped = BytesIO()
    with zipfile.ZipFile(zipped, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("nested/catalog.xlsx", xlsx)
        archive.writestr("readme.txt", "not a medicine document")
    zip_preview = client.post(
        "/api/medicines/import/preview",
        files=[("files", ("medicine-files.zip", zipped.getvalue(), "application/zip"))],
    )
    assert zip_preview.status_code == 200
    assert zip_preview.json()["records"][0]["brand_name"] == catalog_brand
    assert zip_preview.json()["skipped"] == 1

    corrupt_xls = client.post(
        "/api/medicines/import/preview",
        files=[("files", ("broken.xls", b"not an Excel file", "application/octet-stream"))],
    )
    assert corrupt_xls.status_code == 200
    assert corrupt_xls.json()["records"] == []
    assert corrupt_xls.json()["failed"] == 1

    with SessionLocal() as db:
        db.query(Medicine).filter(
            Medicine.brand_name.in_([catalog_brand, docx_brand])
        ).delete(synchronize_session=False)
        db.commit()


def test_headerless_purchase_order_spreadsheet_can_be_previewed_and_imported():
    prefix = uuid.uuid4().hex[:8]
    workbook = make_headerless_purchase_list_xlsx(prefix)
    preview = client.post(
        "/api/medicines/import/preview",
        files=[("files", ("NA List 2.xlsx", workbook, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
    )
    assert preview.status_code == 200
    data = preview.json()
    assert [record["brand_name"] for record in data["records"]] == [
        f"Tab Emanera 20 mg {prefix}",
        f"Cream Avalon Alpha Plus {prefix}",
    ]
    assert data["skipped"] == 2
    assert data["failed"] == 0

    imported = client.post(
        "/api/medicines/import",
        json={"records": [{key: value for key, value in record.items() if key != "duplicate"} for record in data["records"]]},
    )
    assert imported.status_code == 200
    assert imported.json()["imported"] == 2
    assert len(client.get("/api/medicines", params={"search": prefix}).json()) == 2

    with SessionLocal() as db:
        db.query(Medicine).filter(Medicine.brand_name.contains(prefix)).delete(synchronize_session=False)
        db.commit()


def test_catalog_api_allows_local_web_cors_preflight():
    response = client.options(
        "/api/medicines?search=tablet",
        headers={
            "Origin": "http://127.0.0.1:5173",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://127.0.0.1:5173"
