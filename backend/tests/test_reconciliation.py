import uuid
from datetime import datetime, time, timezone
from io import BytesIO
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from reportlab.pdfgen import canvas

from app.database import SessionLocal
from app.main import app, extract_invoice_text
from app.models import (
    CashSession,
    MonthlyReconciliationEntry,
    MonthlyReconciliationSheet,
    Sale,
)


@pytest.fixture
def empty_reconciliation_year():
    with SessionLocal() as db:
        used_years = {
            row[0] for row in db.query(MonthlyReconciliationSheet.year).distinct().all()
        }
        year = next(
            candidate
            for candidate in range(1900, 2199)
            if candidate not in used_years
            and candidate + 1 not in used_years
            and (candidate + 1) % 4 == 0
            and ((candidate + 1) % 100 != 0 or (candidate + 1) % 400 == 0)
        )
    yield year
    with SessionLocal() as db:
        sheet_ids = [
            row[0]
            for row in db.query(MonthlyReconciliationSheet.id)
            .filter(MonthlyReconciliationSheet.year.in_([year, year + 1]))
            .all()
        ]
        if sheet_ids:
            db.query(MonthlyReconciliationEntry).filter(
                MonthlyReconciliationEntry.sheet_id.in_(sheet_ids)
            ).delete(synchronize_session=False)
            db.query(MonthlyReconciliationSheet).filter(
                MonthlyReconciliationSheet.id.in_(sheet_ids)
            ).delete(synchronize_session=False)
            db.commit()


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


def test_monthly_reconciliation_calculates_and_recalculates_saved_balances(
    empty_reconciliation_year,
):
    client = TestClient(app)
    year = empty_reconciliation_year
    created = client.post(
        "/api/reconciliation/monthly",
        json={"year": year, "month": 1},
    )
    assert created.status_code == 201
    assert created.json()["month_days"] == 31
    assert client.post(
        "/api/reconciliation/monthly",
        json={"year": year, "month": 1},
    ).status_code == 409

    for day, amounts in enumerate(
        (
            (100000, 30000, 10000),
            (150000, 50000, 20000),
            (200000, 70000, 30000),
        ),
        start=1,
    ):
        response = client.put(
            f"/api/reconciliation/monthly/{year}/1/entries/{day}",
            json={
                "total_sale_minor": amounts[0],
                "atm_sale_minor": amounts[1],
                "expense_minor": amounts[2],
            },
        )
        assert response.status_code == 200

    sheet = client.get(f"/api/reconciliation/monthly/{year}/1").json()
    assert [
        (entry["daily_balance_minor"], entry["cumulative_balance_minor"])
        for entry in sheet["entries"]
    ] == [(60000, 60000), (80000, 140000), (100000, 240000)]
    assert sheet["total_monthly_sales_minor"] == 450000
    assert sheet["total_monthly_atm_sales_minor"] == 150000
    assert sheet["total_monthly_expenses_minor"] == 60000
    assert sheet["total_daily_balances_minor"] == 240000
    assert sheet["final_cumulative_balance_minor"] == 240000

    edited = client.put(
        f"/api/reconciliation/monthly/{year}/1/entries/1",
        json={
            "total_sale_minor": 110000,
            "atm_sale_minor": 30000,
            "expense_minor": 10000,
        },
    )
    assert edited.status_code == 200
    assert [
        entry["cumulative_balance_minor"] for entry in edited.json()["entries"]
    ] == [70000, 150000, 250000]

    reopened = client.get(f"/api/reconciliation/monthly/{year}/1")
    assert reopened.status_code == 200
    assert reopened.json()["final_cumulative_balance_minor"] == 250000
    assert client.delete(
        f"/api/reconciliation/monthly/{year}/1/entries/2"
    ).status_code == 204
    after_delete = client.get(f"/api/reconciliation/monthly/{year}/1").json()
    assert [entry["day"] for entry in after_delete["entries"]] == [1, 3]
    assert after_delete["entries"][-1]["cumulative_balance_minor"] == 170000
    assert after_delete["total_daily_balances_minor"] == 170000


def test_monthly_reconciliation_validates_cash_and_calendar_days(empty_reconciliation_year):
    client = TestClient(app)
    year = empty_reconciliation_year
    for month, expected_days in ((1, 31), (2, 28), (4, 30)):
        response = client.post(
            "/api/reconciliation/monthly",
            json={"year": year, "month": month},
        )
        assert response.status_code == 201
        assert response.json()["month_days"] == expected_days
    leap_created = client.post(
        "/api/reconciliation/monthly",
        json={"year": year + 1, "month": 2},
    )
    assert leap_created.status_code == 201
    assert leap_created.json()["month_days"] == 29

    invalid_atm = client.put(
        f"/api/reconciliation/monthly/{year}/1/entries/1",
        json={"total_sale_minor": 10000, "atm_sale_minor": 10001, "expense_minor": 0},
    )
    assert invalid_atm.status_code == 422
    invalid_expense = client.put(
        f"/api/reconciliation/monthly/{year}/1/entries/1",
        json={"total_sale_minor": 10000, "atm_sale_minor": 3000, "expense_minor": 7001},
    )
    assert invalid_expense.status_code == 422
    assert client.put(
        f"/api/reconciliation/monthly/{year}/2/entries/29",
        json={"total_sale_minor": 10000, "atm_sale_minor": 0, "expense_minor": 0},
    ).status_code == 422
    assert client.put(
        f"/api/reconciliation/monthly/{year}/1/entries/32",
        json={"total_sale_minor": 10000, "atm_sale_minor": 0, "expense_minor": 0},
    ).status_code == 422


def test_monthly_reconciliation_exports_selected_days_and_summary(empty_reconciliation_year):
    client = TestClient(app)
    year = empty_reconciliation_year
    assert client.post(
        "/api/reconciliation/monthly",
        json={"year": year, "month": 3},
    ).status_code == 201
    client.put(
        f"/api/reconciliation/monthly/{year}/3/entries/1",
        json={"total_sale_minor": 10000, "atm_sale_minor": 3000, "expense_minor": 1000},
    )
    client.put(
        f"/api/reconciliation/monthly/{year}/3/entries/2",
        json={"total_sale_minor": 20000, "atm_sale_minor": 5000, "expense_minor": 2000},
    )

    excel = client.get(
        f"/api/reconciliation/monthly/{year}/3/export.xlsx",
        params={"from_day": 2, "to_day": 2},
    )
    assert excel.status_code == 200
    worksheet = load_workbook(BytesIO(excel.content), data_only=True).active
    assert worksheet["A1"].value == "MONTHLY SALES RECONCILIATION"
    assert worksheet["A6"].value == 2
    assert worksheet["B6"].value == 200
    assert worksheet["F6"].value == 190
    assert worksheet["B6"].number_format == "#,##0.00"
    assert worksheet["B6"].font.name == "Times New Roman"
    assert "Scope: Selected day: 2" in worksheet["A3"].value
    assert worksheet["A8"].value == "MONTHLY FINANCIAL SUMMARY"

    summary = client.get(
        f"/api/reconciliation/monthly/{year}/3/export.xlsx",
        params={"summary_only": "true"},
    )
    summary_sheet = load_workbook(BytesIO(summary.content), data_only=True).active
    assert summary_sheet["A6"].value == "MONTHLY FINANCIAL SUMMARY"
    assert summary_sheet["E7"].value == 300

    pdf = client.get(
        f"/api/reconciliation/monthly/{year}/3/export.pdf",
        params={"from_day": 1, "to_day": 2},
    )
    assert pdf.status_code == 200
    assert pdf.content.startswith(b"%PDF")
    assert client.get(
        f"/api/reconciliation/monthly/{year}/3/export.pdf",
        params={"from_day": 32, "to_day": 32},
    ).status_code == 422
    assert client.get(
        f"/api/reconciliation/monthly/{year}/3/export.xlsx",
        params={"from_day": 3, "to_day": 2},
    ).status_code == 422
