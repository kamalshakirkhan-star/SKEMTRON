import uuid

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models import PurchaseInvoice, PurchaseInvoiceLine, Supplier, SupplierPayment


def test_supplier_and_procurement_invoice():
    client = TestClient(app)
    code = f"SUP-{uuid.uuid4().hex[:8]}"

    supplier = client.post(
        "/api/suppliers",
        json={
            "code": code,
            "name": "Noor Medical Supplies",
            "contact_name": "Noor",
            "phone": "+92-300-1111111",
            "email": "billing@example.com",
        },
    )
    assert supplier.status_code == 201
    supplier_id = supplier.json()["id"]

    invoice = client.post(
        "/api/purchase-invoices",
        json={
            "supplier_id": supplier_id,
            "invoice_number": f"INV-{uuid.uuid4().hex[:8]}",
            "invoice_date": "2026-12-15",
            "due_date": "2027-01-15",
            "currency": "pkr",
            "lines": [
                {
                    "description": "Consultancy supplies",
                    "quantity": 3,
                    "unit_price_minor": 12500,
                    "tax_minor": 1875,
                }
            ],
        },
    )
    assert invoice.status_code == 201
    body = invoice.json()
    assert body["subtotal_minor"] == 37500
    assert body["tax_minor"] == 1875
    assert body["total_minor"] == 39375
    assert body["status"] == "posted"

    listed = client.get("/api/purchase-invoices", params={"supplier_id": supplier_id})
    assert listed.status_code == 200
    assert any(item["id"] == body["id"] for item in listed.json())

    with SessionLocal() as db:
        db.query(PurchaseInvoiceLine).filter(
            PurchaseInvoiceLine.purchase_invoice_id == uuid.UUID(body["id"])
        ).delete()
        db.query(PurchaseInvoice).filter(PurchaseInvoice.id == uuid.UUID(body["id"])).delete()
        db.query(Supplier).filter(Supplier.id == uuid.UUID(supplier_id)).delete()
        db.commit()


def test_procurement_rejects_unknown_supplier():
    response = TestClient(app).post(
        "/api/purchase-invoices",
        json={
            "supplier_id": str(uuid.uuid4()),
            "invoice_number": "UNKNOWN",
            "invoice_date": "2026-12-15",
            "lines": [
                {
                    "description": "Test item",
                    "quantity": 1,
                    "unit_price_minor": 100,
                    "tax_minor": 0,
                }
            ],
        },
    )
    assert response.status_code == 404


def test_supplier_profile_code_search_and_exact_match():
    client = TestClient(app)
    supplier = client.post(
        "/api/suppliers",
        json={
            "name": "Sama Medical Trading",
            "phone": "+966-50-3003003",
            "phone_secondary": "+966-50-4004004",
            "vat_number": "300123456700003",
            "representative_name": "Ahmed Ali",
            "representative_phone": "+966-55-5005005",
        },
    )
    assert supplier.status_code == 201
    supplier_id = supplier.json()["id"]
    assert supplier.json()["code"].startswith("SKEM")
    assert supplier.json()["code"][-3:].isdigit()

    for term in ("Sama Medical Trading", "300123456700003", "966503003003"):
        result = client.get("/api/suppliers", params={"search": term})
        assert result.status_code == 200
        assert any(item["id"] == supplier_id for item in result.json())

    partial_match = client.get("/api/suppliers", params={"search": "Sama Medical"})
    assert partial_match.status_code == 200
    assert all(item["id"] != supplier_id for item in partial_match.json())

    with SessionLocal() as db:
        db.query(Supplier).filter(Supplier.id == uuid.UUID(supplier_id)).delete()
        db.commit()


def test_supplier_payment_history_returns_invoice_details_and_totals():
    client = TestClient(app)
    supplier = client.post(
        "/api/suppliers",
        json={"name": "Payment Test Supplier"},
    )
    assert supplier.status_code == 201
    supplier_id = supplier.json()["id"]

    payment = client.post(
        "/api/supplier-payments",
        json={
            "supplier_id": supplier_id,
            "payment_invoice_number": "PAY-TEST-1",
            "stock_invoice_number": "STOCK-TEST-1",
            "amount_paid_minor": 12500,
            "outstanding_minor": 7500,
            "payment_date": "2026-12-16",
        },
    )
    assert payment.status_code == 201

    history = client.get("/api/supplier-payments", params={"supplier_id": supplier_id})
    assert history.status_code == 200
    body = history.json()
    assert body["totals"] == {"paid_minor": 12500, "outstanding_minor": 7500}
    assert len(body["suppliers"]) == 1
    record = body["suppliers"][0]
    assert record["id"] == payment.json()["id"]
    assert record["supplier_id"] == supplier_id
    assert record["supplier_name"] == "Payment Test Supplier"
    assert record["payment_invoice_number"] == "PAY-TEST-1"
    assert record["stock_invoice_number"] == "STOCK-TEST-1"
    assert record["amount_paid_minor"] == 12500
    assert record["outstanding_minor"] == 7500
    assert record["payment_date"] == "2026-12-16"
    assert record["created_at"]

    with SessionLocal() as db:
        db.query(SupplierPayment).filter(SupplierPayment.id == uuid.UUID(payment.json()["id"])).delete()
        db.query(Supplier).filter(Supplier.id == uuid.UUID(supplier_id)).delete()
        db.commit()
