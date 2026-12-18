import uuid

from fastapi.testclient import TestClient

from app.database import SessionLocal, engine
from app.main import app
from app.models import User


def test_register_and_login():
    client = TestClient(app)
    username = f"user-{uuid.uuid4().hex[:8]}"
    registered = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "display_name": "SKEMTRON Test User",
            "password": "A-secure-test-password",
        },
    )
    assert registered.status_code == 201

    login = client.post(
        "/api/auth/login",
        json={"username": username, "password": "A-secure-test-password"},
    )
    assert login.status_code == 200
    assert login.json()["access_token"]

    case_insensitive_login = client.post(
        "/api/auth/login",
        json={"username": username.upper(), "password": "A-secure-test-password"},
    )
    assert case_insensitive_login.status_code == 200

    engine.dispose()
    restarted_login = client.post(
        "/api/auth/login",
        json={"username": username, "password": "A-secure-test-password"},
    )
    assert restarted_login.status_code == 200

    rejected = client.post(
        "/api/auth/login",
        json={"username": username, "password": "wrong-password"},
    )
    assert rejected.status_code == 401

    with SessionLocal() as db:
        db.query(User).filter(User.username == username).delete()
        db.commit()
