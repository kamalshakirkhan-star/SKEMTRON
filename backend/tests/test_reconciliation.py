import uuid

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models import CashSession


def test_cash_close_detects_variance():
    response = TestClient(app).post(
        "/api/cash-close",
        json={
            "session_date": "2026-12-15",
            "opening_cash_minor": 10000,
            "expected_cash_minor": 50000,
            "counted_cash_minor": 48500,
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["variance_minor"] == -1500
    assert body["status"] == "variance"

    with SessionLocal() as db:
        db.query(CashSession).filter(CashSession.id == uuid.UUID(body["id"])).delete()
        db.commit()
