import uuid

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models import SmsCampaign, SmsMessage


def test_sms_send_requires_gateway_configuration():
    client = TestClient(app)
    campaign = client.post("/api/sms-campaigns", json={"name": "Gateway Test"})
    assert campaign.status_code == 201
    campaign_id = campaign.json()["id"]

    response = client.post(f"/api/sms-campaigns/{campaign_id}/send")
    assert response.status_code in (401, 503)

    with SessionLocal() as db:
        db.query(SmsMessage).filter(SmsMessage.campaign_id == uuid.UUID(campaign_id)).delete()
        db.query(SmsCampaign).filter(SmsCampaign.id == uuid.UUID(campaign_id)).delete()
        db.commit()
