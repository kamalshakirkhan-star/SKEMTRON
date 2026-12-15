import uuid
from datetime import datetime, time, timezone
from io import BytesIO
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from reportlab.pdfgen import canvas

from app.database import SessionLocal
from app.main import app, extract_invoice_text
from app.models import CashSession, Sale


def test_reconciliation_summarizes_sales_and_calculates_balances():
    client = TestClient(app)
    business_timezone = ZoneInfo("Asia/Riyadh")
    session_date = datetime.now(business_timezone).date()
    sale_time = (
        datetime.combine(session_date, time(hour=0, minute=30), tzinfo=business_timezone)
        .astimezone(timezone.utc)
        .replace(tzinfo=None)
    )
    sales = [
        Sale(
            receipt_number=f"REC-{uuid.uuid4().hex[:8]}",
            currency="PKR",
            payment_method=method,
            subtotal_minor=amount,
            tax_minor=0,
            total_minor=amount,
            amount_paid_minor=amount,
            change_minor=0,
            status="posted",
            posted_at=sale_time,
        )
        for method, amount in (("cash", 20000), ("card", 10000), ("credit", 5000))
    ]
    with SessionLocal() as db:
        db.add_all(sales)
        db.commit()
        sale_ids = [sale.id for sale in sales]

    summary = client.get(
        "/api/cash-close/summary",
        params={"session_date": session_date.isoformat()},
    )
    assert summary.status_code == 200
    assert summary.json() == {
        "cash_minor": 20000,
        "atm_minor": 10000,
        "credit_minor": 5000,
        "total_sale_minor": 35000,
    }

    response = client.post(
        "/api/cash-close",
        json={
            "session_date": session_date.isoformat(),
            "opening_cash_minor": 10000,
            "counted_cash_minor": 28500,
            "expense_minor": 1000,
            "expense_description": "Daily supplies",
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["cash_sale_minor"] == 20000
    assert body["atm_sale_minor"] == 10000
    assert body["credit_sale_minor"] == 5000
    assert body["total_sale_minor"] == 35000
    assert body["expense_minor"] == 1000
    assert body["expected_cash_minor"] == 29000
    assert body["atm_balance_minor"] == 10000
    assert body["variance_minor"] == -500
    assert body["status"] == "variance"

    workbook_response = client.get("/api/reports/cash.xlsx")
    assert workbook_response.status_code == 200
    worksheet = load_workbook(BytesIO(workbook_response.content), read_only=True).active
    rows = list(worksheet.iter_rows(values_only=True))
    headers = rows[1]
    assert {"Cash Sale", "ATM Sale", "Credit Sale", "Total Sale", "Expense", "ATM Balance"} <= set(headers)
    assert any(row[1:6] == (20000, 10000, 5000, 35000, 1000) for row in rows[2:])

    pdf_response = client.get("/api/reports/cash.pdf")
    assert pdf_response.status_code == 200
    assert pdf_response.content.startswith(b"%PDF")

    with SessionLocal() as db:
        db.query(CashSession).filter(CashSession.id == uuid.UUID(body["id"])).delete()
        db.query(Sale).filter(Sale.id.in_(sale_ids)).delete(synchronize_session=False)
        db.commit()


def test_dashboard_analytics_returns_monthly_sales_and_projections():
    client = TestClient(app)
    response = client.get("/api/analytics/dashboard")
    assert response.status_code == 200
    body = response.json()
    assert len(body["monthly_sales"]) == 12
    assert {"cash_minor", "atm_minor", "credit_minor", "total_minor"} <= set(
        body["totals_by_method"]
    )
    assert body["average_monthly_minor"] >= 0
    assert body["projections"]["basis_months"] == 3


def test_pdf_invoice_ocr_extracts_text_from_each_page(tmp_path, monkeypatch):
    pdf_path = tmp_path / "invoice.pdf"
    output = BytesIO()
    document = canvas.Canvas(output)
    document.drawString(40, 750, "Invoice page one")
    document.showPage()
    document.drawString(40, 750, "Invoice page two")
    document.save()
    pdf_path.write_bytes(output.getvalue())

    monkeypatch.setattr("app.main.pytesseract.image_to_string", lambda image: "recognized invoice")

    assert extract_invoice_text(str(pdf_path)) == "recognized invoice\nrecognized invoice"
