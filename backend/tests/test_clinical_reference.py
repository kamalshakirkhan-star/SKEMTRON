from io import BytesIO
import uuid

from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas

from app.clinical_reference_service import _extract_page_text, extract_explicit_candidates
from app.main import app


client = TestClient(app)


def make_reference_pdf(diagnosis: str, marker: str = "first") -> bytes:
    output = BytesIO()
    pdf = canvas.Canvas(output)
    lines = [
        f"Diagnosis: {diagnosis}",
        "Generic name: Fixture compound",
        "Brand name: Fixture brand",
        "Strength: Fixture strength",
        "Dose: Fixture dose",
        "Route: Fixture route",
        "Frequency: Fixture frequency",
        "Duration: Fixture duration",
        "Patient category: Adult",
        "Synonyms: Fixture alias",
    ]
    for index, line in enumerate(lines):
        pdf.drawString(48, 790 - index * 24, line)
    pdf.drawString(48, 500, f"Fixture marker: {marker}")
    pdf.save()
    return output.getvalue()


def test_extraction_only_accepts_explicit_labeled_fields():
    candidates = extract_explicit_candidates(
        "\n".join(
            [
                "General discussion that should not be extracted.",
                "Diagnosis: Fixture condition",
                "Generic name: Fixture compound",
                "Dose: Fixture dose",
                "Patient category: Pediatric",
                "Synonyms: Fixture alias, Fixture abbreviation",
            ]
        ),
        page_number=12,
    )
    assert candidates == [
        {
            "diagnosis": "Fixture condition",
            "generic_name": "Fixture compound",
            "dose": "Fixture dose",
            "patient_category": "pediatric",
            "synonyms": ["Fixture alias", "Fixture abbreviation"],
            "source_page": 12,
        }
    ]
    assert extract_explicit_candidates(
        "Fixture condition is discussed. Fixture compound may be considered.",
        page_number=13,
    ) == []
    multiple = extract_explicit_candidates(
        "\n".join(
            [
                "Diagnosis: Another fixture condition",
                "Patient category: Adult",
                "Generic name: Fixture compound A",
                "Dose: Fixture dose A",
                "Generic name: Fixture compound B",
                "Dose: Fixture dose B",
            ]
        ),
        page_number=14,
    )
    assert [item["generic_name"] for item in multiple] == [
        "Fixture compound A",
        "Fixture compound B",
    ]
    assert [item["dose"] for item in multiple] == ["Fixture dose A", "Fixture dose B"]


def test_scanned_pdf_page_falls_back_to_ocr(monkeypatch):
    class TextPage:
        def get_text_range(self):
            return ""

        def close(self):
            pass

    class Image:
        def close(self):
            pass

    class Bitmap:
        def to_pil(self):
            return Image()

        def close(self):
            pass

    class Page:
        def get_textpage(self):
            return TextPage()

        def render(self, scale):
            assert scale == 2
            return Bitmap()

    monkeypatch.setattr("app.clinical_reference_service.pytesseract.image_to_string", lambda image: "OCR fixture text")
    assert _extract_page_text(Page()) == "OCR fixture text"


def test_pdf_upload_review_gate_search_and_source_citations():
    diagnosis = f"Fixture condition {uuid.uuid4().hex[:8]}"
    response = client.post(
        "/api/clinical-reference/books",
        data={"title": "Synthetic fixture reference", "edition": "Fixture edition", "publication_year": "2025"},
        files={"file": ("fixture.pdf", make_reference_pdf(diagnosis), "application/pdf")},
    )
    assert response.status_code == 202
    book = response.json()
    book = next(
        row
        for row in client.get("/api/clinical-reference/books").json()
        if row["id"] == book["id"]
    )
    assert book["status"] == "needs_review"
    assert book["page_count"] == 1
    assert book["draft_count"] == 1

    draft = client.get(
        f"/api/clinical-reference/books/{book['id']}/treatments",
        params={"review_status": "draft"},
    ).json()[0]
    assert draft["source_page"] == 1
    assert draft["reference_title"] == "Synthetic fixture reference"
    assert draft["synonyms"] == ["Fixture alias"]
    assert client.get(
        "/api/clinical-reference/search",
        params={"q": diagnosis},
    ).json() == []

    verified = client.patch(
        f"/api/clinical-reference/treatments/{draft['id']}",
        json={"verified": True},
    )
    assert verified.status_code == 200
    result = client.get(
        "/api/clinical-reference/search",
        params={"q": "Fixture alias", "category": "adult"},
    )
    assert result.status_code == 200
    assert len(result.json()) == 1
    assert result.json()[0]["reference_title"] == "Synthetic fixture reference"
    assert result.json()[0]["reference_edition"] == "Fixture edition"
    assert result.json()[0]["source_page"] == 1
    assert client.get(
        "/api/clinical-reference/search",
        params={"q": "Fixture alias", "category": "pediatric"},
    ).json() == []

    second_response = client.post(
        "/api/clinical-reference/books",
        data={"title": "Second synthetic reference", "edition": "Second edition", "publication_year": "2024"},
        files={"file": ("fixture-two.pdf", make_reference_pdf(diagnosis, "second"), "application/pdf")},
    )
    assert second_response.status_code == 202
    second_book_id = second_response.json()["id"]
    second_book = next(
        row
        for row in client.get("/api/clinical-reference/books").json()
        if row["id"] == second_book_id
    )
    assert second_book["status"] == "needs_review"
    second_draft = client.get(
        f"/api/clinical-reference/books/{second_book_id}/treatments",
        params={"review_status": "draft"},
    ).json()[0]
    second_verified = client.patch(
        f"/api/clinical-reference/treatments/{second_draft['id']}",
        json={"verified": True},
    )
    assert second_verified.status_code == 200
    multiple_references = client.get(
        "/api/clinical-reference/search",
        params={"q": diagnosis, "category": "all"},
    ).json()
    assert {row["reference_title"] for row in multiple_references} == {
        "Synthetic fixture reference",
        "Second synthetic reference",
    }

    duplicate = client.post(
        "/api/clinical-reference/treatments",
        json={
            "reference_book_id": book["id"],
            "diagnosis": diagnosis,
            "synonyms": ["Fixture alias"],
            "generic_name": "Fixture compound",
            "brand_name": "Fixture brand",
            "strength": "Fixture strength",
            "dose": "Fixture dose",
            "route": "Fixture route",
            "frequency": "Fixture frequency",
            "duration": "Fixture duration",
            "patient_category": "adult",
            "source_page": 1,
        },
    )
    assert duplicate.status_code == 409
    assert client.get(f"/api/clinical-reference/treatments/{draft['id']}/export.pdf").content.startswith(b"%PDF")

    assert client.delete(f"/api/clinical-reference/books/{book['id']}").status_code == 409
    assert client.delete(f"/api/clinical-reference/books/{second_book_id}").status_code == 409
    assert client.delete(f"/api/clinical-reference/treatments/{draft['id']}").status_code == 200
    assert client.delete(f"/api/clinical-reference/treatments/{second_draft['id']}").status_code == 200
    assert client.delete(f"/api/clinical-reference/books/{book['id']}").status_code == 200
    assert client.delete(f"/api/clinical-reference/books/{second_book_id}").status_code == 200
