import uuid

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models import Account, JournalEntry, JournalLine


def test_journal_entry_must_balance():
    client = TestClient(app)
    accounts = []
    for code, name, account_type in (
        ("1000", "Cash", "asset"),
        ("4000", "Sales Revenue", "revenue"),
    ):
        response = client.post(
            "/api/accounts",
            json={"code": f"{code}-{uuid.uuid4().hex[:6]}", "name": name, "account_type": account_type},
        )
        assert response.status_code == 201
        accounts.append(response.json())

    response = client.post(
        "/api/journal-entries",
        json={
            "entry_number": f"JE-{uuid.uuid4().hex[:8]}",
            "description": "Test sale posting",
            "entry_date": "2026-12-15",
            "lines": [
                {"account_id": accounts[0]["id"], "debit_minor": 10000, "credit_minor": 0},
                {"account_id": accounts[1]["id"], "debit_minor": 0, "credit_minor": 9000},
            ],
        },
    )
    assert response.status_code == 422

    with SessionLocal() as db:
        for account in accounts:
            db.query(Account).filter(Account.id == uuid.UUID(account["id"])).delete()
        db.commit()


def test_balanced_journal_entry_posts():
    client = TestClient(app)
    account_ids = []
    for code, name, account_type in (
        ("1100", "Bank", "asset"),
        ("4100", "Service Revenue", "revenue"),
    ):
        response = client.post(
            "/api/accounts",
            json={"code": f"{code}-{uuid.uuid4().hex[:6]}", "name": name, "account_type": account_type},
        )
        assert response.status_code == 201
        account_ids.append(response.json()["id"])

    entry_number = f"JE-{uuid.uuid4().hex[:8]}"
    response = client.post(
        "/api/journal-entries",
        json={
            "entry_number": entry_number,
            "description": "Balanced service sale",
            "entry_date": "2026-12-15",
            "lines": [
                {"account_id": account_ids[0], "debit_minor": 25000, "credit_minor": 0},
                {"account_id": account_ids[1], "debit_minor": 0, "credit_minor": 25000},
            ],
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "posted"

    with SessionLocal() as db:
        entry = db.query(JournalEntry).filter(JournalEntry.id == uuid.UUID(body["id"])).first()
        if entry:
            db.query(JournalLine).filter(JournalLine.journal_entry_id == entry.id).delete()
            db.delete(entry)
        for account_id in account_ids:
            db.query(Account).filter(Account.id == uuid.UUID(account_id)).delete()
        db.commit()
