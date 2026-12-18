import { useEffect, useRef, useState, type DragEvent, type FormEvent } from "react";
import { createExtractorFromData } from "node-unrar-js/esm/index.esm.js";
import rarWasmUrl from "node-unrar-js/esm/js/unrar.wasm?url";
import { saveWorkbook } from "./saveWorkbook";
import API from "./api";
import AutocompleteInput, { highlightMatches } from "./AutocompleteInput";

type Medicine = {
  id: string;
  brand_name: string;
  generic_name: string | null;
  active_ingredient: string | null;
  strength: string | null;
  dosage_form: string | null;
  pack_size: string | null;
  manufacturer: string | null;
};

type MedicineFields = Omit<Medicine, "id">;
type PreviewMedicine = MedicineFields & { duplicate: boolean };
type ImportPreview = {
  records: PreviewMedicine[];
  rows_read: number;
  skipped: number;
  duplicates: number;
  failed: number;
  failures: string[];
};
type ImportResult = {
  imported: number;
  skipped: number;
  duplicates: number;
  failed: number;
  errors: Array<{ record: number; error: string }>;
};
type Props = {
  token: string;
  onUnauthorized: () => void;
};

const supportedDocuments = new Set([".xlsx", ".xls", ".docx", ".doc", ".zip"]);
const maxRarOutputBytes = 25 * 1024 * 1024;
const maxRarFiles = 100;

const blankMedicine: MedicineFields = {
  brand_name: "",
  generic_name: "",
  active_ingredient: "",
  strength: "",
  dosage_form: "",
  pack_size: "",
  manufacturer: "",
};

async function errorMessage(response: Response) {
  const body = await response.json().catch(() => null);
  return typeof body?.detail === "string" ? body.detail : `Request failed (${response.status})`;
}

function suffixOf(filename: string) {
  return filename.slice(filename.lastIndexOf(".")).toLowerCase();
}

function safeArchiveFilename(path: string) {
  const name = path.split(/[\\/]/).pop()?.trim();
  if (!name || name === "." || name === "..") throw new Error("The RAR archive contains an invalid filename");
  return name;
}

async function extractRar(file: File): Promise<File[]> {
  if (file.size > 15 * 1024 * 1024) throw new Error("RAR files must be 15 MB or smaller");
  const wasmResponse = await fetch(rarWasmUrl);
  if (!wasmResponse.ok) throw new Error("The RAR extraction component could not be loaded");
  const wasmBinary = await wasmResponse.arrayBuffer();
  const extractor = await createExtractorFromData({
    data: await file.arrayBuffer(),
    wasmBinary,
  });
  const listing = extractor.getFileList();
  if (listing.arcHeader.flags.volume) {
    [...listing.fileHeaders];
    throw new Error("Multi-volume RAR archives are not supported");
  }
  const candidates = [...listing.fileHeaders].filter((header) => {
    const extension = suffixOf(header.name);
    return !header.flags.directory && supportedDocuments.has(extension);
  });
  if (!candidates.length) throw new Error("The RAR archive has no supported Excel or Word files");
  if (candidates.length > maxRarFiles) throw new Error(`RAR archives are limited to ${maxRarFiles} documents`);
  const totalBytes = candidates.reduce((total, header) => total + header.unpSize, 0);
  if (totalBytes > maxRarOutputBytes) throw new Error("RAR documents exceed the 25 MB combined upload limit");
  if (candidates.some((header) => header.unpSize > 15 * 1024 * 1024)) {
    throw new Error("RAR documents must be 15 MB or smaller");
  }
  if (candidates.some((header) => header.flags.encrypted)) {
    throw new Error("Password-protected RAR files are not supported");
  }
  const extracted = [...extractor.extract({ files: candidates.map((header) => header.name) }).files];
  return extracted.flatMap((entry) => {
    if (!entry.extraction || entry.fileHeader.flags.directory) return [];
    const buffer = new ArrayBuffer(entry.extraction.byteLength);
    new Uint8Array(buffer).set(entry.extraction);
    const filename = safeArchiveFilename(entry.fileHeader.name);
    return [new File([buffer], filename, { type: "application/octet-stream" })];
  });
}

export default function MedicineCatalog({ token, onUnauthorized }: Props) {
  const [medicineCount, setMedicineCount] = useState(0);
  const [search, setSearch] = useState("");
  const [selectedDirectoryMedicine, setSelectedDirectoryMedicine] = useState<Medicine | null>(null);
  const [form, setForm] = useState<MedicineFields>(blankMedicine);
  const [editingId, setEditingId] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [importResult, setImportResult] = useState<ImportResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [dragging, setDragging] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);

  const authHeaders = (json = false) => ({
    Authorization: `Bearer ${token}`,
    ...(json ? { "Content-Type": "application/json" } : {}),
  });

  const loadMedicineCount = async () => {
    try {
      const response = await fetch(`${API}/api/medicines/count`, { headers: authHeaders() });
      if (response.status === 401) {
        onUnauthorized();
        return;
      }
      if (!response.ok) throw new Error(await errorMessage(response));
      const result: { count: number } = await response.json();
      if (!Number.isSafeInteger(result.count) || result.count < 0) {
        throw new Error("Medicine count service returned an invalid response");
      }
      setMedicineCount(result.count);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to load medicine count");
    }
  };

  useEffect(() => {
    void loadMedicineCount();
  }, [token]);

  const resetForm = () => {
    setForm(blankMedicine);
    setEditingId("");
    setSelectedDirectoryMedicine(null);
    setSearch("");
  };

  const searchMedicines = async (term: string, signal: AbortSignal) => {
    const response = await fetch(
      `${API}/api/medicines?search=${encodeURIComponent(term)}&limit=20`,
      { headers: authHeaders(), signal },
    );
    if (response.status === 401) {
      onUnauthorized();
      throw new Error("Your session expired. Sign in again.");
    }
    if (!response.ok) throw new Error(await errorMessage(response));
    return response.json() as Promise<Medicine[]>;
  };

  const chooseMedicine = (medicine: Medicine) => {
    setSelectedDirectoryMedicine(medicine);
    setForm({
      brand_name: medicine.brand_name,
      generic_name: medicine.generic_name,
      active_ingredient: medicine.active_ingredient,
      strength: medicine.strength,
      dosage_form: medicine.dosage_form,
      pack_size: medicine.pack_size,
      manufacturer: medicine.manufacturer,
    });
    setEditingId(medicine.id);
  };

  const saveMedicine = async (event: FormEvent) => {
    event.preventDefault();
    setError("");
    setMessage("");
    try {
      const response = await fetch(
        `${API}/api/medicines${editingId ? `/${editingId}` : ""}`,
        {
          method: editingId ? "PATCH" : "POST",
          headers: authHeaders(true),
          body: JSON.stringify(
            Object.fromEntries(
              Object.entries(form).map(([key, value]) => [key, value?.trim() || null]),
            ),
          ),
        },
      );
      if (response.status === 401) {
        onUnauthorized();
        return;
      }
      if (!response.ok) throw new Error(await errorMessage(response));
      const medicine: Medicine = await response.json();
      resetForm();
      setMessage(editingId ? `${medicine.brand_name} updated` : `${medicine.brand_name} added`);
      setSelectedDirectoryMedicine(medicine);
      setSearch(medicine.brand_name);
      await loadMedicineCount();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to save medicine");
    }
  };

  const deleteMedicine = async (medicine: Medicine) => {
    if (!window.confirm(`Delete ${medicine.brand_name} from the medicine database?`)) return;
    setError("");
    setMessage("");
    try {
      const response = await fetch(`${API}/api/medicines/${medicine.id}`, {
        method: "DELETE",
        headers: authHeaders(),
      });
      if (response.status === 401) {
        onUnauthorized();
        return;
      }
      if (!response.ok) throw new Error(await errorMessage(response));
      if (editingId === medicine.id) resetForm();
      else if (selectedDirectoryMedicine?.id === medicine.id) setSelectedDirectoryMedicine(null);
      setMessage(`${medicine.brand_name} deleted`);
      await loadMedicineCount();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to delete medicine");
    }
  };

  const chooseFiles = (selected: FileList | File[]) => {
    setFiles(Array.from(selected));
    setPreview(null);
    setImportResult(null);
    setError("");
    setMessage("");
  };

  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragging(false);
    chooseFiles(event.dataTransfer.files);
  };

  const previewImport = async () => {
    if (!files.length) {
      setError("Choose or drop medicine files before previewing");
      return;
    }
    setBusy(true);
    setError("");
    setMessage("");
    setImportResult(null);
    try {
      const documents: File[] = [];
      for (const file of files) {
        if (suffixOf(file.name) === ".rar") documents.push(...(await extractRar(file)));
        else documents.push(file);
      }
      const formData = new FormData();
      documents.forEach((file) => formData.append("files", file, file.name));
      const response = await fetch(`${API}/api/medicines/import/preview`, {
        method: "POST",
        headers: authHeaders(),
        body: formData,
      });
      if (response.status === 401) {
        onUnauthorized();
        return;
      }
      if (!response.ok) throw new Error(await errorMessage(response));
      const data: ImportPreview = await response.json();
      setPreview(data);
      if (!data.records.length) {
        setMessage("No medicine rows were found. Review the file errors or choose a supported document.");
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to preview medicine files");
    } finally {
      setBusy(false);
    }
  };

  const confirmImport = async () => {
    if (!preview?.records.length) return;
    setBusy(true);
    setError("");
    try {
      const response = await fetch(`${API}/api/medicines/import`, {
        method: "POST",
        headers: authHeaders(true),
        body: JSON.stringify({
          records: preview.records.map(({ duplicate: _duplicate, ...record }) => record),
        }),
      });
      if (response.status === 401) {
        onUnauthorized();
        return;
      }
      if (!response.ok) throw new Error(await errorMessage(response));
      const result: ImportResult = await response.json();
      setImportResult(result);
      setPreview(null);
      setFiles([]);
      if (fileInput.current) fileInput.current.value = "";
      setMessage("Medicine import finished");
      await loadMedicineCount();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to import medicine records");
    } finally {
      setBusy(false);
    }
  };

  const exportDatabase = async () => {
    setError("");
    try {
      const response = await fetch(`${API}/api/medicines/export.xlsx`, {
        headers: authHeaders(),
      });
      if (response.status === 401) {
        onUnauthorized();
        return;
      }
      if (!response.ok) throw new Error(await errorMessage(response));
      await saveWorkbook(await response.blob(), "skemtron-medicine-database.xlsx");
      setMessage("Medicine database exported");
    } catch (reason) {
      if (reason instanceof DOMException && reason.name === "AbortError") return;
      setError(reason instanceof Error ? reason.message : "Unable to export medicine database");
    }
  };

  return (
    <div className="medicine-catalog-module">
      <section className="medicine-import-panel data-card">
        <div className="medicine-section-heading">
          <div>
            <h3>Update Database</h3>
            <p>Preview spreadsheet or document records before importing them.</p>
          </div>
          <button type="button" onClick={() => void exportDatabase()}>Export database to Excel</button>
        </div>
        <div
          className={dragging ? "medicine-dropzone dragging" : "medicine-dropzone"}
          onDragOver={(event) => {
            event.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
        >
          <strong>Drop medicine files here</strong>
          <span>Excel (.xlsx, .xls), Word (.docx, .doc), ZIP, or RAR. Maximum 15 MB per file.</span>
          <div className="medicine-upload-actions">
            <input
              ref={fileInput}
              aria-label="Medicine database files"
              type="file"
              multiple
              accept=".xlsx,.xls,.docx,.doc,.zip,.rar"
              onChange={(event) => event.target.files && chooseFiles(event.target.files)}
            />
            <button type="button" disabled={busy || !files.length} onClick={() => void previewImport()}>
              {busy ? "Processing..." : "Preview import"}
            </button>
          </div>
          {files.length > 0 && (
            <p className="medicine-file-list">{files.map((file) => file.name).join(", ")}</p>
          )}
        </div>

        {preview && (
          <div className="medicine-preview">
            <div className="medicine-preview-summary">
              <strong>{preview.records.length} records found</strong>
              <span>{preview.duplicates} possible duplicates</span>
              <span>{preview.skipped} skipped rows</span>
              <span>{preview.failed} file errors</span>
              <button
                type="button"
                className="primary-button"
                disabled={busy || !preview.records.length}
                onClick={() => void confirmImport()}
              >
                Confirm import
              </button>
            </div>
            {preview.failures.length > 0 && (
              <ul className="medicine-import-errors">
                {preview.failures.map((failure) => <li key={failure}>{failure}</li>)}
              </ul>
            )}
            <div className="medicine-table-wrap medicine-preview-table-wrap">
              <table className="medicine-table">
                <thead>
                  <tr>
                    <th>Brand name</th>
                    <th>Generic name</th>
                    <th>Active ingredient</th>
                    <th>Strength</th>
                    <th>Dosage form</th>
                    <th>Pack size</th>
                    <th>Manufacturer</th>
                    <th>Import status</th>
                  </tr>
                </thead>
                <tbody>
                  {preview.records.map((record, index) => (
                    <tr key={`${record.brand_name}-${index}`}>
                      <td>{record.brand_name}</td>
                      <td>{record.generic_name || "-"}</td>
                      <td>{record.active_ingredient || "-"}</td>
                      <td>{record.strength || "-"}</td>
                      <td>{record.dosage_form || "-"}</td>
                      <td>{record.pack_size || "-"}</td>
                      <td>{record.manufacturer || "-"}</td>
                      <td>{record.duplicate ? "Duplicate - will skip" : "Ready"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
        {importResult && (
          <div className="medicine-import-result" role="status">
            <strong>Import results</strong>
            <span>Imported: {importResult.imported}</span>
            <span>Skipped: {importResult.skipped}</span>
            <span>Duplicates: {importResult.duplicates}</span>
            <span>Failed: {importResult.failed}</span>
            {importResult.errors.map((item) => (
              <span key={`${item.record}-${item.error}`}>Record {item.record}: {item.error}</span>
            ))}
          </div>
        )}
      </section>

      <section className="medicine-catalog-layout">
        <form className="card-form medicine-editor" onSubmit={(event) => void saveMedicine(event)}>
          <h3>{editingId ? "Edit medicine" : "Add medicine manually"}</h3>
          <label>
            Brand / medicine name
            <input
              aria-label="Brand or medicine name"
              required
              maxLength={250}
              value={form.brand_name}
              onChange={(event) => setForm({ ...form, brand_name: event.target.value })}
            />
          </label>
          {(
            [
              ["generic_name", "Generic name"],
              ["active_ingredient", "Active ingredient"],
              ["strength", "Strength"],
              ["dosage_form", "Dosage form"],
              ["pack_size", "Pack size"],
              ["manufacturer", "Manufacturer"],
            ] as const
          ).map(([key, label]) => (
            <label key={key}>
              {label}
              <input
                maxLength={key === "manufacturer" ? 200 : 250}
                value={form[key] || ""}
                onChange={(event) => setForm({ ...form, [key]: event.target.value })}
              />
            </label>
          ))}
          <div className="medicine-editor-actions">
            <button className="primary-button" type="submit">{editingId ? "Save changes" : "Add medicine"}</button>
            {editingId && <button type="button" onClick={resetForm}>Cancel edit</button>}
          </div>
        </form>

        <section className="data-card medicine-directory">
          <div className="medicine-section-heading">
            <div>
              <h3>Medicine database</h3>
              <p>Complete catalog retained and searchable throughout the application.</p>
            </div>
          </div>
          <div className="medicine-count-card">
            <span>MEDICINE DATABASE</span>
            <strong>{medicineCount.toLocaleString()} Medicines Available</strong>
          </div>
          <AutocompleteInput<Medicine>
            label="Search medicines"
            className="medicine-directory-search"
            optionClassName="medicine-option"
            placeholder="Brand, generic, ingredient, strength, or pack size"
            value={search}
            search={searchMedicines}
            getKey={(medicine) => medicine.id}
            getLabel={(medicine) => medicine.brand_name}
            onChange={(value) => {
              setSearch(value);
              setSelectedDirectoryMedicine(null);
            }}
            onSelect={(medicine) => {
              setSearch(medicine.brand_name);
              chooseMedicine(medicine);
            }}
            renderOption={(medicine, term) => {
              const details = [
                medicine.generic_name,
                medicine.active_ingredient,
                medicine.strength,
                medicine.dosage_form,
                medicine.pack_size,
              ].filter(Boolean).join(" · ");
              return (
                <>
                  <strong>{highlightMatches(medicine.brand_name, term)}</strong>
                  <small>{details ? highlightMatches(details, term) : "No additional details"}</small>
                </>
              );
            }}
          />
          {selectedDirectoryMedicine && (
            <div className="medicine-selected-record">
              <span>
                Selected from the existing database: <strong>{selectedDirectoryMedicine.brand_name}</strong>
                <small>{[
                  selectedDirectoryMedicine.generic_name,
                  selectedDirectoryMedicine.active_ingredient,
                  selectedDirectoryMedicine.strength,
                  selectedDirectoryMedicine.dosage_form,
                  selectedDirectoryMedicine.pack_size,
                ].filter(Boolean).join(" · ")}</small>
              </span>
              <button
                type="button"
                className="text-button danger-text"
                onClick={() => void deleteMedicine(selectedDirectoryMedicine)}
              >
                Delete
              </button>
            </div>
          )}
        </section>
      </section>
      {error && <p className="medicine-error" role="alert">{error}</p>}
      {message && <p className="medicine-success" role="status">{message}</p>}
    </div>
  );
}
