from io import BytesIO
import hashlib
import uuid
import zipfile

from fastapi.testclient import TestClient
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.database import SessionLocal, get_backup_directory
from app.main import app, derive_backup_key
from app.models import ClinicalReferenceBook, User


def test_encrypted_backup_requires_authentication():
    response = TestClient(app).post(
        "/api/backups/encrypted",
        params={"passphrase": "A-valid-test-passphrase"},
    )
    assert response.status_code == 401


def test_encrypted_backup_creates_downloadable_package(tmp_path):
    client = TestClient(app)
    book_id = uuid.uuid4()
    pdf_path = tmp_path / f"{book_id}.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 clinical source fixture")
    with SessionLocal() as db:
        db.add(
            ClinicalReferenceBook(
                id=book_id,
                title="Backup fixture reference",
                edition="Fixture edition",
                publication_year=2025,
                original_filename="fixture.pdf",
                stored_path=str(pdf_path),
                content_sha256=hashlib.sha256(str(book_id).encode()).hexdigest(),
                status="needs_review",
                page_count=1,
                processed_pages=1,
                potentially_outdated=False,
            )
        )
        db.commit()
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
    backup_path = get_backup_directory() / response.json()["filename"]
    assert backup_path.exists()
    package = backup_path.read_bytes()
    assert package.startswith(b"SKEMTRON2")
    salt, nonce, encrypted = package[9:25], package[25:37], package[37:]
    archive_bytes = AESGCM(derive_backup_key("A-valid-test-passphrase", salt)).decrypt(
        nonce,
        encrypted,
        None,
    )
    with zipfile.ZipFile(BytesIO(archive_bytes)) as archive:
        assert "database.sqlite" in archive.namelist()
        assert f"clinical-references/{pdf_path.name}" in archive.namelist()
        assert archive.read(f"clinical-references/{pdf_path.name}") == pdf_path.read_bytes()
    backup_path.unlink()
    pdf_path.unlink()

    with SessionLocal() as db:
        db.query(User).filter(User.username == username).delete()
        db.query(ClinicalReferenceBook).filter(ClinicalReferenceBook.id == book_id).delete()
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
    assert downloaded.content.startswith(b"SKEMTRON2")
    (get_backup_directory() / filename).unlink()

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

    (get_backup_directory() / filename).unlink()
    with SessionLocal() as db:
        db.query(User).filter(User.username == username).delete()
        db.commit()
