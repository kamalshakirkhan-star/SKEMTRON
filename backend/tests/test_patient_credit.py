import uuid

from fastapi.testclient import TestClient
import pytest

from app.database import SessionLocal, engine
from app.main import app
from app.models import (
    Account,
    JournalEntry,
    JournalLine,
    Medicine,
    Patient,
    PatientCreditAllocation,
    PatientCreditItem,
    PatientCreditLedgerEntry,
    PatientCreditPayment,
    PatientCreditTransaction,
    Sale,
    SaleLine,
)


client = TestClient(app)


@pytest.fixture(autouse=True)
def remove_credit_test_records():
    yield
    with SessionLocal() as db:
        patient_ids = [
            patient.id
            for patient in db.query(Patient)
            .filter(Patient.full_name.like("Credit Test %"))
            .all()
        ]
        if not patient_ids:
            return
        transactions = (
            db.query(PatientCreditTransaction)
            .filter(PatientCreditTransaction.patient_id.in_(patient_ids))
            .all()
        )
        transaction_ids = [transaction.id for transaction in transactions]
        sale_ids = [transaction.sale_id for transaction in transactions]
        payments = (
            db.query(PatientCreditPayment)
            .filter(PatientCreditPayment.patient_id.in_(patient_ids))
            .all()
        )
        payment_ids = [payment.id for payment in payments]
        journal_ids = [
            entry.id
            for entry in db.query(JournalEntry)
            .filter(JournalEntry.description.ilike("Patient%credit%"))
            .all()
        ]
        if journal_ids:
            db.query(JournalLine).filter(JournalLine.journal_entry_id.in_(journal_ids)).delete(
                synchronize_session=False
            )
            db.query(JournalEntry).filter(JournalEntry.id.in_(journal_ids)).delete(
                synchronize_session=False
            )
        db.query(PatientCreditLedgerEntry).filter(
            PatientCreditLedgerEntry.patient_id.in_(patient_ids)
        ).delete(synchronize_session=False)
        if payment_ids:
            db.query(PatientCreditAllocation).filter(
                PatientCreditAllocation.payment_id.in_(payment_ids)
            ).delete(synchronize_session=False)
        if transaction_ids:
            db.query(PatientCreditAllocation).filter(
                PatientCreditAllocation.credit_transaction_id.in_(transaction_ids)
            ).delete(synchronize_session=False)
            db.query(PatientCreditItem).filter(
                PatientCreditItem.credit_transaction_id.in_(transaction_ids)
            ).delete(synchronize_session=False)
            db.query(PatientCreditTransaction).filter(
                PatientCreditTransaction.id.in_(transaction_ids)
            ).delete(synchronize_session=False)
        if payment_ids:
            db.query(PatientCreditPayment).filter(
                PatientCreditPayment.id.in_(payment_ids)
            ).delete(synchronize_session=False)
        sale_ids.extend(
            sale.id
            for sale in db.query(Sale)
            .filter(Sale.patient_id.in_(patient_ids), Sale.payment_method == "credit")
            .all()
        )
        if sale_ids:
            db.query(SaleLine).filter(SaleLine.sale_id.in_(sale_ids)).delete(
                synchronize_session=False
            )
            db.query(Sale).filter(Sale.id.in_(sale_ids)).delete(synchronize_session=False)
        account_codes = [
            account.code
            for account in db.query(Account)
            .filter(Account.code.like("PATIENT-%"))
            .all()
        ]
        if account_codes:
            account_ids = [
                account.id
                for account in db.query(Account)
                .filter(Account.code.in_(account_codes))
                .all()
            ]
            for account_id in account_ids:
                if not db.query(JournalLine.id).filter(JournalLine.account_id == account_id).first():
                    db.query(Account).filter(Account.id == account_id).delete(
                        synchronize_session=False
                    )
        db.query(Medicine).filter(Medicine.brand_name.like("Credit Medicine %")).delete(
            synchronize_session=False
        )
        db.query(Patient).filter(Patient.id.in_(patient_ids)).delete(synchronize_session=False)
        db.commit()


def create_patient_and_medicines():
    suffix = uuid.uuid4().hex[:8]
    patient_response = client.post(
        "/api/patients",
        json={"full_name": f"Credit Test {suffix}", "phone": f"555{suffix[:7]}"},
    )
    assert patient_response.status_code == 201
    patient = patient_response.json()
    medicines = []
    for brand in (f"Credit Medicine A {suffix}", f"Credit Medicine B {suffix}"):
        response = client.post(
            "/api/medicines",
            json={"brand_name": brand, "generic_name": "Credit test generic", "strength": "10 mg"},
        )
        assert response.status_code == 201
        medicines.append(response.json())
    return patient, medicines


def test_credit_sale_partial_and_full_payment_are_audited_and_idempotent():
    patient, medicines = create_patient_and_medicines()
    sale_payload = {
        "patient_id": patient["id"],
        "idempotency_key": f"credit-sale-{uuid.uuid4()}",
        "lines": [
            {"medicine_id": medicines[0]["id"], "quantity": 2, "unit_price_minor": 1250},
            {"medicine_id": medicines[1]["id"], "quantity": 1, "unit_price_minor": 500},
        ],
    }

    sale_response = client.post("/api/credit/sales", json=sale_payload)
    assert sale_response.status_code == 201
    credit_sale = sale_response.json()
    assert credit_sale["total_minor"] == 3000
    assert credit_sale["outstanding_minor"] == 3000
    assert len(credit_sale["products"]) == 2
    assert credit_sale["status"] == "unpaid"

    retried_sale = client.post("/api/credit/sales", json=sale_payload)
    assert retried_sale.status_code == 201
    assert retried_sale.json()["id"] == credit_sale["id"]
    conflicting_retry = client.post(
        "/api/credit/sales",
        json={**sale_payload, "lines": [sale_payload["lines"][0]]},
    )
    assert conflicting_retry.status_code == 409

    payment_payload = {
        "patient_id": patient["id"],
        "idempotency_key": f"credit-payment-{uuid.uuid4()}",
        "amount_minor": 1000,
        "payment_date": "2026-12-18",
        "payment_method": "cash",
        "allocate_fifo": True,
    }
    payment_response = client.post("/api/credit/payments", json=payment_payload)
    assert payment_response.status_code == 201
    payment = payment_response.json()
    assert payment["amount_minor"] == 1000
    assert payment["allocations"][0]["amount_minor"] == 1000
    assert payment["outstanding_minor"] == 2000
    duplicate_payment = client.post("/api/credit/payments", json=payment_payload)
    assert duplicate_payment.status_code == 201
    assert duplicate_payment.json()["id"] == payment["id"]
    conflicting_payment_retry = client.post(
        "/api/credit/payments",
        json={**payment_payload, "amount_minor": 900},
    )
    assert conflicting_payment_retry.status_code == 409

    overpayment = client.post(
        "/api/credit/payments",
        json={
            **payment_payload,
            "idempotency_key": f"overpayment-{uuid.uuid4()}",
            "amount_minor": 2001,
        },
    )
    assert overpayment.status_code == 422

    final_payment_response = client.post(
        "/api/credit/payments",
        json={
            **payment_payload,
            "idempotency_key": f"final-payment-{uuid.uuid4()}",
            "amount_minor": 2000,
            "payment_method": "bank_transfer",
            "credit_transaction_id": credit_sale["id"],
            "allocate_fifo": False,
        },
    )
    assert final_payment_response.status_code == 201
    assert final_payment_response.json()["outstanding_minor"] == 0
    historical_receipt = client.get(f"/api/credit/payments/{payment['id']}")
    assert historical_receipt.status_code == 200
    assert historical_receipt.json()["outstanding_minor"] == 2000

    detail = client.get(f"/api/credit/sales/{credit_sale['id']}")
    assert detail.status_code == 200
    assert detail.json()["paid_minor"] == 3000
    assert detail.json()["status"] == "paid"

    summary = client.get("/api/credit/summary").json()
    assert summary["total_credit_sales_minor"] == 3000
    assert summary["total_payments_received_minor"] == 3000
    assert summary["total_outstanding_minor"] == 0

    register = client.get("/api/credit/sales", params={"search": patient["code"]}).json()
    assert register["total"] == 1
    assert register["items"][0]["status"] == "paid"
    ledger = client.get("/api/credit/ledger", params={"patient_id": patient["id"]}).json()
    assert ledger["total"] == 3
    assert [entry["running_balance_minor"] for entry in reversed(ledger["items"])] == [
        3000,
        2000,
        0,
    ]

    with SessionLocal() as db:
        sale = db.query(Sale).filter(Sale.receipt_number == credit_sale["transaction_number"]).one()
        assert sale.currency == "SAR"
        assert sale.payment_method == "credit"
        assert sale.amount_paid_minor == 0
        assert db.query(SaleLine).filter(SaleLine.sale_id == sale.id).count() == 2
        assert db.query(JournalEntry).filter(
            JournalEntry.description.like("Patient credit%")
        ).count() >= 3
        assert db.query(JournalLine).count() >= 6

    engine.dispose()
    persisted = client.get(f"/api/credit/sales/{credit_sale['id']}")
    assert persisted.status_code == 200
    assert persisted.json()["outstanding_minor"] == 0

    excel_sales = client.get("/api/credit/sales/export.xlsx")
    excel_ledger = client.get("/api/credit/ledger/export.xlsx")
    assert excel_sales.status_code == 200
    assert excel_sales.content.startswith(b"PK")
    assert excel_ledger.status_code == 200
    assert excel_ledger.content.startswith(b"PK")


def test_fifo_payment_spans_oldest_credit_transactions_first():
    patient, medicines = create_patient_and_medicines()
    credit_sale_ids = []
    credit_sale_numbers = []
    for index in range(2):
        response = client.post(
            "/api/credit/sales",
            json={
                "patient_id": patient["id"],
                "idempotency_key": f"fifo-sale-{uuid.uuid4()}",
                "lines": [
                    {
                        "medicine_id": medicines[index]["id"],
                        "quantity": 1,
                        "unit_price_minor": 1000 * (index + 1),
                    }
                ],
            },
        )
        assert response.status_code == 201
        credit_sale_ids.append(response.json()["id"])
        credit_sale_numbers.append(response.json()["transaction_number"])

    payment_response = client.post(
        "/api/credit/payments",
        json={
            "patient_id": patient["id"],
            "idempotency_key": f"fifo-payment-{uuid.uuid4()}",
            "amount_minor": 1500,
            "payment_date": "2026-12-18",
            "payment_method": "card",
            "allocate_fifo": True,
        },
    )
    assert payment_response.status_code == 201
    assert payment_response.json()["allocations"] == [
        {"transaction_number": credit_sale_numbers[0], "amount_minor": 1000},
        {"transaction_number": credit_sale_numbers[1], "amount_minor": 500},
    ]

    oldest = client.get(f"/api/credit/sales/{credit_sale_ids[0]}").json()
    newest = client.get(f"/api/credit/sales/{credit_sale_ids[1]}").json()
    assert oldest["status"] == "paid"
    assert newest["paid_minor"] == 500
    assert newest["outstanding_minor"] == 1500


def test_credit_patient_and_medicine_search_are_reused():
    patient, medicines = create_patient_and_medicines()
    sale_response = client.post(
        "/api/credit/sales",
        json={
            "patient_id": patient["id"],
            "idempotency_key": f"credit-search-{uuid.uuid4()}",
            "lines": [
                {"medicine_id": medicines[0]["id"], "quantity": 1, "unit_price_minor": 1250},
            ],
        },
    )
    assert sale_response.status_code == 201
    patient_matches = client.get(
        "/api/credit/patients",
        params={"search": "Credit Test", "limit": 20},
    )
    assert patient_matches.status_code == 200
    patient_matches = patient_matches.json()
    medicine_matches = client.get(
        "/api/medicines",
        params={"search": "Credit 10", "limit": 20},
    ).json()
    one_character_medicine_matches = client.get(
        "/api/medicines",
        params={"search": "C", "limit": 20},
    ).json()
    fuzzy_medicine_matches = client.get(
        "/api/medicines",
        params={"search": "Credut", "limit": 20},
    ).json()

    assert any(item["id"] == patient["id"] for item in patient_matches)
    patient_match = next(item for item in patient_matches if item["id"] == patient["id"])
    assert patient_match["total_credit_minor"] == 1250
    assert patient_match["outstanding_minor"] == 1250
    assert patient_match["paid_minor"] == 0
    assert any(item["id"] == medicines[0]["id"] for item in medicine_matches)
    assert any(item["id"] == medicines[0]["id"] for item in one_character_medicine_matches)
    assert any(item["id"] == medicines[0]["id"] for item in fuzzy_medicine_matches)

    count = client.get("/api/medicines/count")
    assert count.status_code == 200
    assert count.json()["count"] >= 2


def test_pos_credit_sale_is_registered_in_patient_credit_ledger():
    patient, _medicines = create_patient_and_medicines()
    receipt_number = f"POS-CREDIT-{uuid.uuid4().hex[:8]}"
    response = client.post(
        "/api/sales",
        json={
            "patient_id": patient["id"],
            "receipt_number": receipt_number,
            "currency": "SAR",
            "payment_method": "credit",
            "amount_paid_minor": 0,
            "lines": [
                {
                    "description": "POS medicine sale",
                    "quantity": 2,
                    "unit_price_minor": 750,
                    "tax_minor": 0,
                }
            ],
        },
    )
    assert response.status_code == 201
    credit_register = client.get(
        "/api/credit/sales",
        params={"search": patient["code"]},
    ).json()
    assert credit_register["total"] == 1
    assert credit_register["items"][0]["total_minor"] == 1500
    assert credit_register["items"][0]["products"][0]["description"] == "POS medicine sale"

    rejected_paid_credit = client.post(
        "/api/sales",
        json={
            "patient_id": patient["id"],
            "receipt_number": f"{receipt_number}-PAID",
            "currency": "SAR",
            "payment_method": "credit",
            "amount_paid_minor": 100,
            "lines": [
                {
                    "description": "POS medicine sale",
                    "quantity": 1,
                    "unit_price_minor": 750,
                    "tax_minor": 0,
                }
            ],
        },
    )
    assert rejected_paid_credit.status_code == 422
