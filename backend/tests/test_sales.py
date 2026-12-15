import uuid

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models import Sale, SaleLine


def test_posted_sale_calculates_total_and_change():
    client = TestClient(app)
    receipt = f"R-{uuid.uuid4().hex[:8]}"
    response = client.post(
        "/api/sales",
        json={
            "receipt_number": receipt,
            "currency": "pkr",
            "payment_method": "cash",
            "amount_paid_minor": 50000,
            "lines": [
                {
                    "description": "Consultation service",
                    "quantity": 2,
                    "unit_price_minor": 20000,
                    "tax_minor": 500,
                }
            ],
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["subtotal_minor"] == 40000
    assert body["tax_minor"] == 500
    assert body["total_minor"] == 40500
    assert body["change_minor"] == 9500
    assert body["status"] == "posted"

    with SessionLocal() as db:
        db.query(SaleLine).filter(SaleLine.sale_id == uuid.UUID(body["id"])).delete()
        db.query(Sale).filter(Sale.id == uuid.UUID(body["id"])).delete()
        db.commit()


def test_sale_rejects_insufficient_payment():
    response = TestClient(app).post(
        "/api/sales",
        json={
            "receipt_number": f"R-{uuid.uuid4().hex[:8]}",
            "currency": "PKR",
            "payment_method": "card",
            "amount_paid_minor": 100,
            "lines": [
                {
                    "description": "Service",
                    "quantity": 1,
                    "unit_price_minor": 500,
                    "tax_minor": 0,
                }
            ],
        },
    )
    assert response.status_code == 422
