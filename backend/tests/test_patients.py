import uuid

from fastapi.testclient import TestClient

from app.database import SessionLocal, engine
from app.main import app
from app.models import Patient


def unique_code(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def test_patient_crud_and_search():
    client = TestClient(app)
    code = unique_code("PAT")

    created = client.post(
        "/api/patients",
        json={
            "code": code,
            "full_name": "Ayesha Khan",
            "phone": "+92-300-0000000",
            "primary_language": "Urdu",
            "marketing_consent": True,
        },
    )
    assert created.status_code == 201
    patient = created.json()

    listed = client.get("/api/patients", params={"search": "Ayesha Khan"})
    assert listed.status_code == 200
    assert any(item["id"] == patient["id"] for item in listed.json())

    updated = client.patch(
        f"/api/patients/{patient['id']}",
        json={"full_name": "Ayesha Rahman", "marketing_consent": False},
    )
    assert updated.status_code == 200
    assert updated.json()["full_name"] == "Ayesha Rahman"
    assert updated.json()["marketing_consent"] is False

    engine.dispose()
    fetched = client.get(f"/api/patients/{patient['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["code"].startswith("AK")
    assert fetched.json()["code"][-3:].isdigit()

    with SessionLocal() as db:
        db.query(Patient).filter(Patient.id == uuid.UUID(patient["id"])).delete()
        db.commit()


def test_duplicate_patient_mobile_is_rejected():
    client = TestClient(app)
    payload = {
        "full_name": "Test Patient",
        "phone": "+92-300-1234567",
        "primary_language": "English",
        "marketing_consent": False,
    }

    assert client.post("/api/patients", json=payload).status_code == 201
    assert client.post("/api/patients", json=payload).status_code == 409

    with SessionLocal() as db:
        db.query(Patient).filter(Patient.phone == "+92-300-1234567").delete()
        db.commit()


def test_patient_code_uses_initials_and_global_sequence():
    client = TestClient(app)
    shakir = client.post(
        "/api/patients",
        json={
            "full_name": "Shakir Khan",
            "phone": "+92-300-1111111",
            "primary_language": "English",
            "marketing_consent": False,
        },
    )
    bilal = client.post(
        "/api/patients",
        json={
            "full_name": "Bilal Khan",
            "phone": "+92-300-2222222",
            "primary_language": "English",
            "marketing_consent": False,
        },
    )
    assert shakir.status_code == 201
    assert bilal.status_code == 201
    assert shakir.json()["code"].startswith("SK")
    assert bilal.json()["code"].startswith("BK")
    assert shakir.json()["code"][-3:].isdigit()
    assert bilal.json()["code"][-3:].isdigit()
    assert int(bilal.json()["code"][-3:]) == int(shakir.json()["code"][-3:]) + 1

    with SessionLocal() as db:
        db.query(Patient).filter(Patient.phone.in_(["+92-300-1111111", "+92-300-2222222"])).delete()
        db.commit()


def test_registration_accepts_two_word_full_name_and_phone():
    client = TestClient(app)
    response = client.post(
        "/api/patients",
        json={
            "full_name": "Ameer Al-Dawsari",
            "phone": "+966-50-5555555",
            "primary_language": "Arabic",
            "marketing_consent": True,
        },
    )
    assert response.status_code == 201
    assert response.json()["code"].startswith("AA")
    assert response.json()["code"][-3:].isdigit()

    with SessionLocal() as db:
        db.query(Patient).filter(Patient.phone == "+966-50-5555555").delete()
        db.commit()


def test_patient_can_be_found_by_code_phone_or_name():
    client = TestClient(app)
    created = client.post(
        "/api/patients",
        json={
            "full_name": "Searchable Patient",
            "phone": "+966-50-7788990",
            "primary_language": "English",
            "marketing_consent": False,
        },
    )
    assert created.status_code == 201
    patient = created.json()

    for term in (patient["code"], "966507788990", "Searchable Patient"):
        results = client.get("/api/patients", params={"search": term})
        assert results.status_code == 200
        assert any(item["id"] == patient["id"] for item in results.json())

    partial_match = client.get("/api/patients", params={"search": "Searchable"})
    assert partial_match.status_code == 200
    assert any(item["id"] == patient["id"] for item in partial_match.json())

    for term in ("Searchable 778", "S", "778"):
        partial_match = client.get("/api/patients", params={"search": term})
        assert partial_match.status_code == 200
        assert any(item["id"] == patient["id"] for item in partial_match.json())

    with SessionLocal() as db:
        db.query(Patient).filter(Patient.id == uuid.UUID(patient["id"])).delete()
        db.commit()
