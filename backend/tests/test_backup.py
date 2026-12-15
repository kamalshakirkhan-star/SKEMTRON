import uuid
from pathlib import Path

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models import User


def test_encrypted_backup_requires_authentication():
    response = TestClient(app).post(
        "/api/backups/encrypted",
        params={"passphrase": "A-valid-test-passphrase"},
    )
    assert response.status_code == 401


def test_encrypted_backup_creates_downloadable_package():
    client = TestClient(app)
    username = f"backup-{uuid.uuid4().hex[:8]}"
    registered = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "display_name": "Backup Test",
            "password": "A-secure-test-password",
        },
    )
    assert registered.status_code == 201
    login = client.post(
        "/api/auth/login",
        json={"username": username, "password": "A-secure-test-password"},
    )
    token = login.json()["access_token"]

    response = client.post(
        "/api/backups/encrypted",
        params={"passphrase": "A-valid-test-passphrase"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    backup_path = Path("backups") / response.json()["filename"]
    assert backup_path.exists()
    assert backup_path.read_bytes().startswith(b"SKEMTRON1")
    backup_path.unlink()

    with SessionLocal() as db:
        db.query(User).filter(User.username == username).delete()
        db.commit()


def test_encrypted_backup_list_and_download():
    client = TestClient(app)
    username = f"backup-list-{uuid.uuid4().hex[:8]}"
    registered = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "display_name": "Backup List Test",
            "password": "A-secure-test-password",
        },
    )
    assert registered.status_code == 201
    login = client.post(
        "/api/auth/login",
        json={"username": username, "password": "A-secure-test-password"},
    )
    token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    created = client.post(
        "/api/backups/encrypted",
        params={"passphrase": "A-valid-test-passphrase"},
        headers=headers,
    )
    assert created.status_code == 200
    filename = created.json()["filename"]

    listed = client.get("/api/backups", headers=headers)
    assert listed.status_code == 200
    assert any(item["filename"] == filename for item in listed.json())

    downloaded = client.get(f"/api/backups/{filename}", headers=headers)
    assert downloaded.status_code == 200
    assert downloaded.content.startswith(b"SKEMTRON1")
    (Path("backups") / filename).unlink()

    with SessionLocal() as db:
        db.query(User).filter(User.username == username).delete()
        db.commit()


def test_backup_name_starts_with_date_and_optional_suffix():
    client = TestClient(app)
    username = f"backup-name-{uuid.uuid4().hex[:8]}"
    registered = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "display_name": "Backup Name Test",
            "password": "A-secure-test-password",
        },
    )
    assert registered.status_code == 201
    login = client.post(
        "/api/auth/login",
        json={"username": username, "password": "A-secure-test-password"},
    )
    token = login.json()["access_token"]

    created = client.post(
        "/api/backups/encrypted",
        params={
            "passphrase": "A-valid-test-passphrase",
            "name_suffix": "Morning Copy",
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert created.status_code == 200
    filename = created.json()["filename"]
    assert filename.endswith("Morning-Copy.skemtron")
    assert "," in filename

    (Path("backups") / filename).unlink()
    with SessionLocal() as db:
        db.query(User).filter(User.username == username).delete()
        db.commit()
