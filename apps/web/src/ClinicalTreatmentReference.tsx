import { FormEvent, useEffect, useRef, useState } from "react";

type Book = {
  id: string;
  title: string;
  edition: string | null;
  publication_year: number | null;
  original_filename: string;
  status: string;
  page_count: number;
  processed_pages: number;
  processing_error: string | null;
  potentially_outdated: boolean;
  draft_count: number;
  verified_count: number;
  created_at: string;
};

type Treatment = {
  id: string;
  reference_book_id: string;
  diagnosis: string;
  synonyms: string[];
  generic_name: string;
  brand_name: string | null;
  strength: string | null;
  dose: string | null;
  route: string | null;
  frequency: string | null;
  duration: string | null;
  patient_category: string;
  weight_based_dose: string | null;
  treatment_option: string | null;
  maximum_dose: string | null;
  safety_notes: string | null;
  source_page: number;
  reference_title: string;
  reference_edition: string | null;
  reference_year: number | null;
  potentially_outdated: boolean;
  verified: boolean;
};

type TreatmentForm = Omit<
  Treatment,
  | "id"
  | "reference_book_id"
  | "reference_title"
  | "reference_edition"
  | "reference_year"
  | "potentially_outdated"
  | "verified"
  | "synonyms"
> & { synonyms: string };

const API = "http://127.0.0.1:8000";
const emptyForm = (): TreatmentForm => ({
  diagnosis: "",
  synonyms: "",
  generic_name: "",
  brand_name: "",
  strength: "",
  dose: "",
  route: "",
  frequency: "",
  duration: "",
  patient_category: "unspecified",
  weight_based_dose: "",
  treatment_option: "",
  maximum_dose: "",
  safety_notes: "",
  source_page: 1,
});
const unspecified = "Not specified in reference";

function formFromTreatment(treatment: Treatment): TreatmentForm {
  return {
    diagnosis: treatment.diagnosis,
    synonyms: treatment.synonyms.join(", "),
    generic_name: treatment.generic_name,
    brand_name: treatment.brand_name || "",
    strength: treatment.strength || "",
    dose: treatment.dose || "",
    route: treatment.route || "",
    frequency: treatment.frequency || "",
    duration: treatment.duration || "",
    patient_category: treatment.patient_category,
    weight_based_dose: treatment.weight_based_dose || "",
    treatment_option: treatment.treatment_option || "",
    maximum_dose: treatment.maximum_dose || "",
    safety_notes: treatment.safety_notes || "",
    source_page: treatment.source_page,
  };
}

function treatmentPayload(form: TreatmentForm) {
  return {
    ...form,
    synonyms: form.synonyms.split(",").map((value) => value.trim()).filter(Boolean),
    brand_name: form.brand_name || null,
    strength: form.strength || null,
    dose: form.dose || null,
    route: form.route || null,
    frequency: form.frequency || null,
    duration: form.duration || null,
    weight_based_dose: form.weight_based_dose || null,
    treatment_option: form.treatment_option || null,
    maximum_dose: form.maximum_dose || null,
    safety_notes: form.safety_notes || null,
  };
}

export default function ClinicalTreatmentReference({
  token,
  onUnauthorized,
}: {
  token: string;
  onUnauthorized: () => void;
}) {
  const searchRef = useRef<HTMLInputElement>(null);
  const uploadRef = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("all");
  const [results, setResults] = useState<Treatment[]>([]);
  const [suggestions, setSuggestions] = useState<Treatment[]>([]);
  const [books, setBooks] = useState<Book[]>([]);
  const [selectedBookId, setSelectedBookId] = useState("");
  const [reviewStatus, setReviewStatus] = useState("draft");
  const [candidates, setCandidates] = useState<Treatment[]>([]);
  const [editingId, setEditingId] = useState("");
  const [form, setForm] = useState<TreatmentForm>(emptyForm);
  const [addingNew, setAddingNew] = useState(false);
  const [title, setTitle] = useState("");
  const [edition, setEdition] = useState("");
  const [publicationYear, setPublicationYear] = useState("");
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function request(path: string, init?: RequestInit) {
    const response = await fetch(`${API}${path}`, {
      ...init,
      headers: {
        Authorization: `Bearer ${token}`,
        ...(init?.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
        ...init?.headers,
      },
    });
    if (response.status === 401) {
      onUnauthorized();
      throw new Error("Your session expired. Sign in again.");
    }
    if (!response.ok) {
      const body = await response.json().catch(() => null);
      throw new Error(body?.detail || `Request failed (${response.status})`);
    }
    if (response.status === 204) return null;
    return response.json();
  }

  async function loadBooks() {
    const rows = await request("/api/clinical-reference/books");
    setBooks(rows);
    if (!selectedBookId && rows.length) setSelectedBookId(rows[0].id);
  }

  async function loadCandidates(bookId = selectedBookId, status = reviewStatus) {
    if (!bookId) {
      setCandidates([]);
      return;
    }
    const rows = await request(
      `/api/clinical-reference/books/${bookId}/treatments?review_status=${status}`,
    );
    setCandidates(rows);
  }

  useEffect(() => {
    searchRef.current?.focus();
    loadBooks().catch((reason) => setError(reason.message));
  }, []);

  useEffect(() => {
    if (selectedBookId) {
      loadCandidates(selectedBookId, reviewStatus).catch((reason) => setError(reason.message));
    } else {
      setCandidates([]);
    }
  }, [selectedBookId, reviewStatus]);

  useEffect(() => {
    const selected = books.find((book) => book.id === selectedBookId);
    if (selected && selected.status !== "queued" && selected.status !== "processing") {
      loadCandidates(selectedBookId, reviewStatus).catch((reason) => setError(reason.message));
    }
  }, [books, selectedBookId, reviewStatus]);

  useEffect(() => {
    const pending = books.some((book) => book.status === "queued" || book.status === "processing");
    if (!pending) return;
    const timer = window.setInterval(() => {
      loadBooks().catch((reason) => setError(reason.message));
    }, 1500);
    return () => window.clearInterval(timer);
  }, [books]);

  useEffect(() => {
    if (query.trim().length < 2) {
      setSuggestions([]);
      return;
    }
    let active = true;
    const timer = window.setTimeout(() => {
      request(`/api/clinical-reference/search?q=${encodeURIComponent(query.trim())}&category=${category}`)
        .then((rows) => {
          if (active) setSuggestions(rows);
        })
        .catch((reason) => {
          if (active) setError(reason.message);
        });
    }, 180);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [query, category]);

  async function performSearch(term: string) {
    setError("");
    setMessage("");
    if (term.trim().length < 2) {
      setResults([]);
      setError("Enter at least two characters to search.");
      return;
    }
    try {
      const rows = await request(
        `/api/clinical-reference/search?q=${encodeURIComponent(term.trim())}&category=${category}`,
      );
      setResults(rows);
      setSuggestions([]);
      if (!rows.length) setMessage("No treatment regimen found in uploaded references.");
    } catch (reason) {
      setError((reason as Error).message);
    }
  }

  async function search(event?: FormEvent) {
    event?.preventDefault();
    await performSearch(query);
  }

  async function uploadBook(event: FormEvent) {
    event.preventDefault();
    if (!selectedFile) {
      setError("Choose a PDF reference book first.");
      return;
    }
    setBusy(true);
    setError("");
    setMessage("");
    const body = new FormData();
    body.append("file", selectedFile);
    body.append("title", title);
    if (edition) body.append("edition", edition);
    if (publicationYear) body.append("publication_year", publicationYear);
    try {
      const book = await request("/api/clinical-reference/books", { method: "POST", body });
      setSelectedBookId(book.id);
      setTitle("");
      setEdition("");
      setPublicationYear("");
      setSelectedFile(null);
      if (uploadRef.current) uploadRef.current.value = "";
      setMessage(`Added "${book.title}". PDF processing is running in the background.`);
      await loadBooks();
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function beginEdit(treatment: Treatment) {
    setEditingId(treatment.id);
    setAddingNew(false);
    setForm(formFromTreatment(treatment));
  }

  async function saveTreatment(verify: boolean) {
    if (!selectedBookId || !form.diagnosis.trim() || !form.generic_name.trim()) {
      setError("Diagnosis and generic medication name are required.");
      return;
    }
    if (verify && !window.confirm("Verify this source-cited regimen and make it searchable?")) return;
    setBusy(true);
    setError("");
    try {
      const payload = treatmentPayload(form);
      if (addingNew) {
        await request("/api/clinical-reference/treatments", {
          method: "POST",
          body: JSON.stringify({ ...payload, reference_book_id: selectedBookId, verified: verify }),
        });
      } else {
        await request(`/api/clinical-reference/treatments/${editingId}`, {
          method: "PATCH",
          body: JSON.stringify({ ...payload, verified: verify }),
        });
      }
      setEditingId("");
      setAddingNew(false);
      setForm(emptyForm());
      await Promise.all([loadBooks(), loadCandidates()]);
      setMessage(verify ? "Treatment verified and published to local search." : "Draft saved.");
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function removeTreatment(treatment: Treatment) {
    if (!window.confirm(`Delete the treatment for ${treatment.diagnosis}?`)) return;
    try {
      await request(`/api/clinical-reference/treatments/${treatment.id}`, { method: "DELETE" });
      await Promise.all([loadBooks(), loadCandidates()]);
    } catch (reason) {
      setError((reason as Error).message);
    }
  }

  async function toggleOutdated(book: Book) {
    try {
      await request(`/api/clinical-reference/books/${book.id}`, {
        method: "PATCH",
        body: JSON.stringify({ potentially_outdated: !book.potentially_outdated }),
      });
      await loadBooks();
    } catch (reason) {
      setError((reason as Error).message);
    }
  }

  async function retryBook(book: Book) {
    try {
      await request(`/api/clinical-reference/books/${book.id}/retry`, { method: "POST" });
      await loadBooks();
    } catch (reason) {
      setError((reason as Error).message);
    }
  }

  async function rescanBook(book: Book) {
    if (!window.confirm(`Rescan all ${book.page_count} pages of "${book.title}" using the current extraction rules? Existing drafts and verified records will be preserved.`)) return;
    setBusy(true);
    setError("");
    try {
      await request(`/api/clinical-reference/books/${book.id}/rescan`, { method: "POST" });
      await loadBooks();
      setMessage(`Rescanning "${book.title}" in the background.`);
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function removeBook(book: Book) {
    if (!window.confirm(`Delete "${book.title}" and its unverified extracted drafts?`)) return;
    try {
      await request(`/api/clinical-reference/books/${book.id}`, { method: "DELETE" });
      if (selectedBookId === book.id) setSelectedBookId("");
      await loadBooks();
    } catch (reason) {
      setError((reason as Error).message);
    }
  }

  async function copyTreatment(treatment: Treatment) {
    const lines = [
      `DIAGNOSIS: ${treatment.diagnosis}`,
      "",
      "Rx",
      `${treatment.generic_name}${treatment.strength ? ` ${treatment.strength}` : ""}`,
      ...(treatment.brand_name ? [`Brand: ${treatment.brand_name}`] : []),
      ...(treatment.treatment_option ? [`Treatment option: ${treatment.treatment_option}`] : []),
      `Dose: ${treatment.dose || unspecified}`,
      `Route: ${treatment.route || unspecified}`,
      `Frequency: ${treatment.frequency || unspecified}`,
      `Duration: ${treatment.duration || unspecified}`,
      `Patient category: ${treatment.patient_category}`,
      ...(treatment.weight_based_dose ? [`Weight-based dose: ${treatment.weight_based_dose}`] : []),
      ...(treatment.maximum_dose ? [`Maximum dose: ${treatment.maximum_dose}`] : []),
      ...(treatment.safety_notes ? [`Safety note: ${treatment.safety_notes}`] : []),
      "",
      `Reference: ${treatment.reference_title}; ${treatment.reference_edition || "edition not specified"}; page ${treatment.source_page}.`,
      "Clinical reference only — not an authorized prescription. Pharmacist verification required.",
    ];
    try {
      await navigator.clipboard.writeText(lines.join("\n"));
      setMessage("Treatment reference copied.");
    } catch {
      setError("Clipboard access is unavailable in this window.");
    }
  }

  function downloadPdf(treatment: Treatment) {
    fetch(`${API}/api/clinical-reference/treatments/${treatment.id}/export.pdf`, {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then(async (response) => {
        if (response.status === 401) {
          onUnauthorized();
          throw new Error("Your session expired. Sign in again.");
        }
        if (!response.ok) throw new Error("PDF export failed.");
        const url = URL.createObjectURL(await response.blob());
        const link = document.createElement("a");
        link.href = url;
        link.download = `clinical-reference-${treatment.id}.pdf`;
        link.click();
        URL.revokeObjectURL(url);
      })
      .catch((reason) => setError((reason as Error).message));
  }

  const selectedBook = books.find((book) => book.id === selectedBookId);
  const uniqueSuggestions = Array.from(
    new Map(suggestions.map((item) => [item.diagnosis, item])).values(),
  ).slice(0, 8);

  return (
    <section className="clinical-reference">
      <div className="clinical-reference-search card-form">
        <p className="eyebrow dark">Local clinical library</p>
        <h3>Search verified treatment references</h3>
        <form onSubmit={search}>
          <label className="clinical-diagnosis-field">
            Diagnosis
            <input
              ref={searchRef}
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Escape") setSuggestions([]);
              }}
              placeholder="Enter a diagnosis, synonym, or abbreviation"
              autoComplete="off"
            />
            {uniqueSuggestions.length > 0 && (
              <div className="clinical-suggestions" role="listbox">
                {uniqueSuggestions.map((suggestion) => (
                  <button
                    type="button"
                    key={suggestion.id}
                    onClick={() => {
                      setQuery(suggestion.diagnosis);
                      setSuggestions([]);
                      performSearch(suggestion.diagnosis);
                    }}
                  >
                    {suggestion.diagnosis}
                  </button>
                ))}
              </div>
            )}
          </label>
          <label>
            Patient category
            <select value={category} onChange={(event) => setCategory(event.target.value)}>
              <option value="all">All available regimens</option>
              <option value="adult">Adult</option>
              <option value="pediatric">Pediatric</option>
              <option value="pregnancy">Pregnancy</option>
            </select>
          </label>
          <button type="submit">Search treatment</button>
        </form>
        {error && <p className="clinical-alert error" role="alert">{error}</p>}
        {message && <p className="clinical-alert" role="status">{message}</p>}
      </div>

      {results.length > 0 && (
        <section className="clinical-results">
          <div className="clinical-results-heading">
            <h3>DIAGNOSIS: {results[0].diagnosis.toUpperCase()}</h3>
            <span>Rx</span>
          </div>
          <div className="clinical-rx-list">
            {results.map((treatment, index) => (
              <article className="clinical-rx-card" key={treatment.id}>
                <div className="clinical-rx-title">
                  <strong>{index + 1}. {treatment.generic_name}{treatment.strength ? ` ${treatment.strength}` : ""}</strong>
                  {treatment.treatment_option && <span>{treatment.treatment_option}</span>}
                </div>
                {treatment.brand_name && <p>Brand: {treatment.brand_name}</p>}
                <p>Dose: {treatment.dose || unspecified}</p>
                <p>Route: {treatment.route || unspecified}</p>
                <p>Frequency: {treatment.frequency || unspecified}</p>
                <p>Duration: {treatment.duration || unspecified}</p>
                {treatment.patient_category !== "unspecified" && <p>Patient category: {treatment.patient_category}</p>}
                {treatment.weight_based_dose && <p>Weight-based dose: {treatment.weight_based_dose}</p>}
                {treatment.maximum_dose && <p>Maximum dose: {treatment.maximum_dose}</p>}
                {treatment.safety_notes && <p>Safety note: {treatment.safety_notes}</p>}
                <footer>
                  <span>
                    Reference: {treatment.reference_title}
                    {treatment.reference_edition ? `, ${treatment.reference_edition}` : ""}
                    {treatment.reference_year ? ` (${treatment.reference_year})` : ""}, page {treatment.source_page}
                    {treatment.potentially_outdated && <b className="clinical-outdated"> · Marked potentially outdated</b>}
                  </span>
                  <div className="clinical-actions">
                    <button type="button" className="secondary-button" onClick={() => copyTreatment(treatment)}>Copy</button>
                    <button type="button" className="secondary-button" onClick={() => window.print()}>Print</button>
                    <button type="button" className="secondary-button" onClick={() => downloadPdf(treatment)}>Export PDF</button>
                  </div>
                </footer>
              </article>
            ))}
          </div>
          <p className="clinical-disclaimer">Clinical reference only — not an authorized prescription. Pharmacist verification required.</p>
        </section>
      )}

      <section className="clinical-library card-form">
        <div>
          <p className="eyebrow dark">Reference library</p>
          <h3>Upload and manage reference books</h3>
          <p className="clinical-help">
            PDF pages are processed locally. Scanned pages use OCR. Only clearly labelled fields are extracted;
            explicit medication mentions in treatment sections are also extracted into unverified candidates.
            No missing dose, route, frequency, or duration is inferred. Every candidate stays unpublished until
            a pharmacist reviews and verifies it.
          </p>
        </div>
        <form className="clinical-upload" onSubmit={uploadBook}>
          <label>Book or guideline title<input required maxLength={250} value={title} onChange={(event) => setTitle(event.target.value)} /></label>
          <label>Edition<input maxLength={100} value={edition} onChange={(event) => setEdition(event.target.value)} /></label>
          <label>Publication year<input type="number" min="1800" max="2200" value={publicationYear} onChange={(event) => setPublicationYear(event.target.value)} /></label>
          <label className="clinical-file-drop" onDragOver={(event) => event.preventDefault()} onDrop={(event) => {
            event.preventDefault();
            const file = event.dataTransfer.files[0];
            if (file) setSelectedFile(file);
          }}>
            PDF reference
            <input
              ref={uploadRef}
              type="file"
              accept="application/pdf,.pdf"
              onChange={(event) => setSelectedFile(event.target.files?.[0] || null)}
            />
            <small>{selectedFile?.name || "Choose or drop a PDF here"}</small>
          </label>
          <button type="submit" disabled={busy}>{busy ? "Uploading…" : "Upload and scan book"}</button>
        </form>

        <div className="clinical-book-list">
          {books.length === 0 && <p>No reference books uploaded.</p>}
          {books.map((book) => (
            <article key={book.id} className={`clinical-book-row ${book.id === selectedBookId ? "selected" : ""}`}>
              <button type="button" className="clinical-book-select" onClick={() => setSelectedBookId(book.id)}>
                <strong>{book.title}</strong>
                <span>{[book.edition, book.publication_year, book.original_filename].filter(Boolean).join(" · ")}</span>
                <small>
                  {book.status === "processing"
                    ? `Processing page ${book.processed_pages} of ${book.page_count || "…"}`
                    : book.status === "queued"
                      ? "Queued for processing"
                      : book.status === "failed"
                        ? `Processing failed: ${book.processing_error || "Unknown error"}`
                        : `Scan complete · ${book.processed_pages}/${book.page_count} pages · ${book.draft_count} drafts · ${book.verified_count} verified`}
                </small>
              </button>
              <div className="clinical-actions">
                <label className="clinical-outdated-toggle">
                  <input type="checkbox" checked={book.potentially_outdated} onChange={() => toggleOutdated(book)} />
                  Potentially outdated
                </label>
                {book.status === "failed" && (
                  <button type="button" className="secondary-button" onClick={() => retryBook(book)}>Retry scan</button>
                )}
                {book.status === "needs_review" && (
                  <button type="button" className="secondary-button" disabled={busy} onClick={() => rescanBook(book)}>Rescan book</button>
                )}
                <button type="button" className="secondary-button" onClick={() => removeBook(book)}>Delete</button>
              </div>
            </article>
          ))}
        </div>
      </section>

      {selectedBook && (
        <section className="clinical-review card-form">
          <div className="clinical-review-heading">
            <div>
              <p className="eyebrow dark">Pharmacist review</p>
              <h3>Extracted treatment records — {selectedBook.title}</h3>
            </div>
            <div className="clinical-review-controls">
              <label>
                Show
                <select value={reviewStatus} onChange={(event) => setReviewStatus(event.target.value)}>
                  <option value="draft">Unverified drafts</option>
                  <option value="verified">Verified records</option>
                  <option value="all">All records</option>
                </select>
              </label>
              <button type="button" onClick={() => {
                setAddingNew(true);
                setEditingId("");
                setForm(emptyForm());
              }}>Add treatment manually</button>
            </div>
          </div>

          {(addingNew || editingId) && (
            <TreatmentEditor
              form={form}
              setForm={setForm}
              busy={busy}
              isNew={addingNew}
              verified={candidates.find((item) => item.id === editingId)?.verified || false}
              onSaveDraft={() => saveTreatment(false)}
              onVerify={() => saveTreatment(true)}
              onCancel={() => {
                setEditingId("");
                setAddingNew(false);
                setForm(emptyForm());
              }}
            />
          )}

          {candidates.length === 0 && !addingNew && (
            <p className="clinical-help">
              {selectedBook.status === "needs_review" &&
                selectedBook.draft_count === 0 &&
                selectedBook.verified_count === 0
                ? `Scan complete: ${selectedBook.processed_pages} of ${selectedBook.page_count} pages processed; no explicit medication candidates were detected. Add a treatment manually with its exact source page, or rescan after updating extraction rules.`
                : "No records match this review filter."}
            </p>
          )}
          <div className="clinical-candidate-list">
            {candidates.map((candidate) => (
              <article className="clinical-candidate" key={candidate.id}>
                <div>
                  <strong>{candidate.diagnosis} — {candidate.generic_name}{candidate.strength ? ` ${candidate.strength}` : ""}</strong>
                  <span>Page {candidate.source_page} · {candidate.patient_category} · {candidate.verified ? "Verified" : "Draft"}</span>
                  <small>Dose: {candidate.dose || unspecified} · Route: {candidate.route || unspecified} · Frequency: {candidate.frequency || unspecified} · Duration: {candidate.duration || unspecified}</small>
                </div>
                <div className="clinical-actions">
                  <button type="button" className="secondary-button" onClick={() => beginEdit(candidate)}>Edit / verify</button>
                  <button type="button" className="secondary-button" onClick={() => removeTreatment(candidate)}>Delete</button>
                </div>
              </article>
            ))}
          </div>
        </section>
      )}
    </section>
  );
}

function TreatmentEditor({
  form,
  setForm,
  busy,
  isNew,
  verified,
  onSaveDraft,
  onVerify,
  onCancel,
}: {
  form: TreatmentForm;
  setForm: (form: TreatmentForm) => void;
  busy: boolean;
  isNew: boolean;
  verified: boolean;
  onSaveDraft: () => void;
  onVerify: () => void;
  onCancel: () => void;
}) {
  const textFields: Array<[Exclude<keyof TreatmentForm, "source_page">, string]> = [
    ["diagnosis", "Diagnosis"],
    ["synonyms", "Diagnosis synonyms (comma separated)"],
    ["generic_name", "Generic medication name"],
    ["brand_name", "Brand name, if stated"],
    ["strength", "Strength"],
    ["dose", "Dose per administration"],
    ["route", "Route"],
    ["frequency", "Frequency"],
    ["duration", "Duration"],
    ["weight_based_dose", "Weight-based dose, if stated"],
    ["treatment_option", "First-line / alternative label, if stated"],
    ["maximum_dose", "Maximum dose, if stated"],
    ["safety_notes", "Essential warning, if stated"],
  ];
  return (
    <div className="clinical-editor">
      <h4>{isNew ? "Add source-backed treatment" : "Review and edit extracted treatment"}</h4>
      <div className="clinical-editor-grid">
        {textFields.map(([key, label]) => (
          <label key={key}>{label}
            <input
              value={String(form[key] ?? "")}
              onChange={(event) => setForm({ ...form, [key]: event.target.value })}
              required={key === "diagnosis" || key === "generic_name"}
            />
          </label>
        ))}
        <label>Patient category
          <select value={form.patient_category} onChange={(event) => setForm({ ...form, patient_category: event.target.value })}>
            <option value="unspecified">Unspecified in reference</option>
            <option value="adult">Adult</option>
            <option value="pediatric">Pediatric</option>
            <option value="pregnancy">Pregnancy</option>
          </select>
        </label>
        <label>Source page
          <input type="number" min="1" value={form.source_page} onChange={(event) => setForm({ ...form, source_page: Number(event.target.value) })} required />
        </label>
      </div>
      <div className="clinical-actions">
        <button type="button" className="secondary-button" onClick={onCancel}>Cancel</button>
        <button type="button" className="secondary-button" onClick={onSaveDraft} disabled={busy}>Save draft</button>
        {!verified && <button type="button" onClick={onVerify} disabled={busy}>Verify &amp; publish</button>}
        {verified && <span className="clinical-verified-label">Verified and searchable</span>}
      </div>
      <p className="clinical-help">Keep every value exactly as shown in the cited reference. Leave absent details blank; search displays them as “Not specified in reference”.</p>
    </div>
  );
}
