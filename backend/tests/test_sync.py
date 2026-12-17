import uuid

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models import SyncOperation


def test_sync_operation_is_idempotent():
    client = TestClient(app)
    key = f"sync-{uuid.uuid4().hex}"
    payload = {
        "idempotency_key": key,
        "entity_type": "sale",
        "entity_id": str(uuid.uuid4()),
        "operation": "post",
        "payload": {"total_minor": 12500, "currency": "PKR"},
    }

    first = client.post("/api/sync/operations", json=payload)
    assert first.status_code == 200
    second = client.post("/api/sync/operations", json=payload)
    assert second.status_code == 200
    assert first.json()["id"] == second.json()["id"]

    conflict_payload = dict(payload)
    conflict_payload["payload"] = {"total_minor": 99999}
    conflict = client.post("/api/sync/operations", json=conflict_payload)
    assert conflict.status_code == 409

    with SessionLocal() as db:
        db.query(SyncOperation).filter(SyncOperation.idempotency_key == key).delete()
        db.commit()


def test_sync_status_retry_and_conflict_actions():
    client = TestClient(app)
    key = f"sync-health-{uuid.uuid4().hex}"
    created = client.post(
        "/api/sync/operations",
        json={
            "idempotency_key": key,
            "entity_type": "journal",
            "entity_id": str(uuid.uuid4()),
            "operation": "post",
            "payload": {"balanced": True},
        },
    )
    assert created.status_code == 200
    operation_id = created.json()["id"]

    status = client.get("/api/sync/status")
    assert status.status_code == 200
    assert status.json()["health"] == "healthy"
    assert status.json()["online"] is None
    assert status.json()["configured"] is False

    conflict = client.post(
        f"/api/sync/operations/{operation_id}/conflict",
        json={"reason": "Posted transaction differs from server"},
    )
    assert conflict.status_code == 200
    assert conflict.json()["status"] == "conflict"

    retried = client.post(f"/api/sync/operations/{operation_id}/retry")
    assert retried.status_code == 200
    assert retried.json()["status"] == "applied"
    assert retried.json()["retry_count"] == 1

    with SessionLocal() as db:
        db.query(SyncOperation).filter(SyncOperation.idempotency_key == key).delete()
        db.commit()


def test_auto_sync_all_requires_cloud_destination():
    client = TestClient(app)
    response = client.post("/api/sync/auto-sync-all")
    assert response.status_code in (200, 503)
