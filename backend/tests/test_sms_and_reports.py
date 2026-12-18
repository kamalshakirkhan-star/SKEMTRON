import uuid

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models import Patient, SmsCampaign, SmsMessage


def test_sms_campaign_prepares_only_consented_patients_once():
    client = TestClient(app)
    patient_code = f"P-{uuid.uuid4().hex[:8]}"
    patient = client.post(
        "/api/patients",
        json={
            "code": patient_code,
            "full_name": "SMS Test Patient",
            "phone": "+92-300-9999999",
            "primary_language": "Urdu",
            "marketing_consent": True,
        },
    )
    assert patient.status_code == 201
    patient_id = patient.json()["id"]

    campaign = client.post("/api/sms-campaigns", json={"name": "Urdu Test Campaign"})
    assert campaign.status_code == 201
    campaign_id = campaign.json()["id"]

    prepared = client.post(f"/api/sms-campaigns/{campaign_id}/prepare")
    assert prepared.status_code == 200
    repeated = client.post(f"/api/sms-campaigns/{campaign_id}/prepare")
    assert repeated.status_code == 200
    assert repeated.json()["messages_prepared"] == 0

    with SessionLocal() as db:
        db.query(SmsMessage).filter(SmsMessage.campaign_id == uuid.UUID(campaign_id)).delete()
        db.query(SmsCampaign).filter(SmsCampaign.id == uuid.UUID(campaign_id)).delete()
        db.query(Patient).filter(Patient.id == uuid.UUID(patient_id)).delete()
        db.commit()


def test_sales_reports_are_downloadable():
    client = TestClient(app)
    excel = client.get("/api/reports/sales.xlsx")
    pdf = client.get("/api/reports/sales.pdf")
    assert excel.status_code == 200
    assert excel.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"


def test_extended_reports_are_downloadable():
    client = TestClient(app)
    for report in (
        "suppliers",
        "patients",
        "cash",
        "journals",
        "profit-loss",
        "projections",
        "cards",
        "sms",
    ):
        excel = client.get(f"/api/reports/{report}.xlsx")
        pdf = client.get(f"/api/reports/{report}.pdf")
        assert excel.status_code == 200
        assert pdf.status_code == 200


def test_procurement_endpoints_are_removed():
    client = TestClient(app)
    assert client.get("/api/purchase-invoices").status_code == 404
    assert client.post("/api/purchase-invoices", json={}).status_code == 404
    assert client.get("/api/reports/procurement.xlsx").status_code == 404
    assert client.get("/api/reports/procurement.pdf").status_code == 404


def test_preview_auto_routes_by_primary_language_and_excludes_unsubscribed():
    client = TestClient(app)
    created_patients = []
    for language, unsubscribed in (("Urdu", False), ("English", False), ("Arabic", True)):
        patient = client.post(
            "/api/patients",
            json={
                "code": f"P-{uuid.uuid4().hex[:8]}",
                "full_name": f"{language} Patient",
                "phone": f"+96{uuid.uuid4().int % 100000000:08d}",
                "primary_language": language,
                "marketing_consent": True,
                "marketing_unsubscribed": unsubscribed,
            },
        )
        assert patient.status_code == 201
        created_patients.append(patient.json())

    campaign = client.post(
        "/api/sms-campaigns",
        json={
            "name": "Automatic Routing Test",
            "pharmacy_name": "Sama Al Dawa Pharmacy, Mushrifa Jeddah",
        },
    )
    assert campaign.status_code == 201

    campaign_id = campaign.json()["id"]
    preview = client.get(f"/api/sms-campaigns/{campaign_id}/preview")
    assert preview.status_code == 200
    body = preview.json()
    preview_ids = {item["patient_id"] for item in body["previews"]}
    assert {patient["id"] for patient in created_patients if patient["full_name"] != "Arabic Patient"} & preview_ids
    assert not any(
        item["patient_id"] == created_patients[2]["id"]
        for item in body["previews"]
    )
    for item in body["previews"]:
        if item["language"] == "Urdu":
            assert "منتظر" in item["message"]
        if item["language"] == "English":
            assert "Thank you" in item["message"]
        assert "Sama Al Dawa Pharmacy, Mushrifa Jeddah" in item["message"]

    with SessionLocal() as db:
        for patient in created_patients:
            db.query(Patient).filter(Patient.id == uuid.UUID(patient["id"])).delete()
        db.query(SmsCampaign).filter(SmsCampaign.id == uuid.UUID(campaign_id)).delete()
        db.commit()
