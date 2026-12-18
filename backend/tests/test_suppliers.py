import uuid

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models import Supplier, SupplierPayment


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

    for term in (
        "Sama Medical Trading",
        "Sama Medical",
        supplier.json()["code"][-3:],
        "300123456700003",
        "966503003003",
        "503003",
        "Sama 503003",
        "S",
        "5",
    ):
        result = client.get("/api/suppliers", params={"search": term})
        assert result.status_code == 200
        assert any(item["id"] == supplier_id for item in result.json())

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

    second_payment = client.post(
        "/api/supplier-payments",
        json={
            "supplier_id": supplier_id,
            "payment_invoice_number": "PAY-TEST-2",
            "stock_invoice_number": "STOCK-TEST-1",
            "amount_paid_minor": 5000,
            "outstanding_minor": 2500,
            "payment_date": "2026-12-17",
        },
    )
    assert second_payment.status_code == 201

    duplicate_invoice = client.post(
        "/api/supplier-payments",
        json={
            "supplier_id": supplier_id,
            "payment_invoice_number": " pay-test-1 ",
            "stock_invoice_number": "STOCK-TEST-2",
            "amount_paid_minor": 1000,
            "outstanding_minor": 0,
            "payment_date": "2026-12-18",
        },
    )
    assert duplicate_invoice.status_code == 409

    history = client.get("/api/supplier-payments", params={"supplier_id": supplier_id})
    assert history.status_code == 200
    body = history.json()
    assert body["totals"] == {"paid_minor": 17500, "outstanding_minor": 10000}
    assert len(body["suppliers"]) == 2
    records_by_invoice = {
        record["payment_invoice_number"]: record for record in body["suppliers"]
    }
    assert set(records_by_invoice) == {"PAY-TEST-1", "PAY-TEST-2"}
    assert records_by_invoice["PAY-TEST-1"]["id"] == payment.json()["id"]
    assert records_by_invoice["PAY-TEST-1"]["supplier_id"] == supplier_id
    assert records_by_invoice["PAY-TEST-1"]["supplier_name"] == "Payment Test Supplier"
    assert records_by_invoice["PAY-TEST-1"]["stock_invoice_number"] == "STOCK-TEST-1"
    assert records_by_invoice["PAY-TEST-1"]["amount_paid_minor"] == 12500
    assert records_by_invoice["PAY-TEST-1"]["outstanding_minor"] == 7500
    assert records_by_invoice["PAY-TEST-1"]["payment_date"] == "2026-12-16"
    assert records_by_invoice["PAY-TEST-1"]["created_at"]
    assert records_by_invoice["PAY-TEST-2"]["id"] == second_payment.json()["id"]
    assert records_by_invoice["PAY-TEST-2"]["stock_invoice_number"] == "STOCK-TEST-1"

    with SessionLocal() as db:
        db.query(SupplierPayment).filter(
            SupplierPayment.supplier_id == uuid.UUID(supplier_id)
        ).delete()
        db.query(Supplier).filter(Supplier.id == uuid.UUID(supplier_id)).delete()
        db.commit()
