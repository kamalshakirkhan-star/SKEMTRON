import { useEffect, useRef, useState } from "react";
import { saveWorkbook } from "./saveWorkbook";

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

type OrderLine = {
  id: string;
  medicine_id: string | null;
  brand_name: string;
  generic_name: string | null;
  pack_size: string | null;
  quantity_packs: number;
};

type PurchaseOrder = {
  id: string;
  order_number: string;
  status: string;
  total_packs: number;
  lines: OrderLine[];
};

type Props = {
  token: string;
  onUnauthorized: () => void;
};

const API = "http://127.0.0.1:8000";
async function errorMessage(response: Response) {
  const body = await response.json().catch(() => null);
  return typeof body?.detail === "string" ? body.detail : `Request failed (${response.status})`;
}

export default function PurchaseOrders({ token, onUnauthorized }: Props) {
  const [query, setQuery] = useState("");
  const [matches, setMatches] = useState<Medicine[]>([]);
  const [activeMatch, setActiveMatch] = useState(0);
  const [selectedMedicine, setSelectedMedicine] = useState<Medicine | null>(null);
  const [packs, setPacks] = useState("1");
  const [lines, setLines] = useState<OrderLine[]>([]);
  const [savedOrders, setSavedOrders] = useState<PurchaseOrder[]>([]);
  const [draftId, setDraftId] = useState("");
  const [selectedDraftId, setSelectedDraftId] = useState("");
  const [orderNumber, setOrderNumber] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const medicineInput = useRef<HTMLInputElement>(null);
  const packsInput = useRef<HTMLInputElement>(null);
  const requestId = useRef(0);

  const headers = (json = false) => ({
    Authorization: `Bearer ${token}`,
    ...(json ? { "Content-Type": "application/json" } : {}),
  });

  const loadOrders = async () => {
    try {
      const response = await fetch(`${API}/api/purchase-orders`, { headers: headers() });
      if (response.status === 401) {
        onUnauthorized();
        return;
      }
      if (!response.ok) throw new Error(await errorMessage(response));
      setSavedOrders(await response.json());
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to load saved purchase orders");
    }
  };

  useEffect(() => {
    void loadOrders();
  }, []);

  useEffect(() => {
    const request = ++requestId.current;
    if (!query.trim() || selectedMedicine) {
      setMatches([]);
      setActiveMatch(0);
      return;
    }
    const timer = window.setTimeout(async () => {
      try {
        const response = await fetch(
          `${API}/api/medicines?search=${encodeURIComponent(query.trim())}&limit=50`,
          { headers: headers() },
        );
        if (request !== requestId.current) return;
        if (response.status === 401) {
          onUnauthorized();
          return;
        }
        if (!response.ok) throw new Error(await errorMessage(response));
        setMatches(await response.json());
        setActiveMatch(0);
        setError("");
      } catch (reason) {
        if (request === requestId.current) {
          setMatches([]);
          setError(reason instanceof Error ? reason.message : "Medicine search failed");
        }
      }
    }, 140);
    return () => window.clearTimeout(timer);
  }, [query, selectedMedicine, token]);

  const chooseMedicine = (medicine: Medicine) => {
    setSelectedMedicine(medicine);
    setQuery(medicine.brand_name);
    setMatches([]);
    window.setTimeout(() => packsInput.current?.focus(), 0);
  };

  const clearDraft = (confirm = true) => {
    if (confirm && lines.length && !window.confirm("Clear all medicines from this purchase order?")) return;
    setLines([]);
    setDraftId("");
    setSelectedDraftId("");
    setOrderNumber("");
    setSelectedMedicine(null);
    setQuery("");
    setPacks("1");
    setMessage("Purchase order list cleared");
    window.setTimeout(() => medicineInput.current?.focus(), 0);
  };

  const addSelectedMedicine = () => {
    const quantity = Number(packs);
    if (!selectedMedicine) {
      setError("Select a medicine from the search results first");
      medicineInput.current?.focus();
      return;
    }
    if (!Number.isSafeInteger(quantity) || quantity <= 0 || quantity > 1_000_000) {
      setError("Enter a whole number of packs between 1 and 1,000,000");
      packsInput.current?.focus();
      return;
    }
    const existing = lines.find((line) => line.medicine_id === selectedMedicine.id);
    if (existing && existing.quantity_packs + quantity > 1_000_000) {
      setError("Combined packs for this medicine cannot exceed 1,000,000");
      packsInput.current?.focus();
      return;
    }
    setLines((current) => {
      if (existing) {
        return current.map((line) =>
          line.medicine_id === selectedMedicine.id
            ? { ...line, quantity_packs: line.quantity_packs + quantity }
            : line,
        );
      }
      return [
        ...current,
        {
          id: selectedMedicine.id,
          medicine_id: selectedMedicine.id,
          brand_name: selectedMedicine.brand_name,
          generic_name: selectedMedicine.generic_name,
          pack_size: selectedMedicine.pack_size,
          quantity_packs: quantity,
        },
      ];
    });
    setSelectedMedicine(null);
    setQuery("");
    setPacks("1");
    setError("");
    setMessage("");
    window.setTimeout(() => medicineInput.current?.focus(), 0);
  };

  const saveDraft = async (): Promise<PurchaseOrder | null> => {
    if (!lines.length || lines.some((line) => line.quantity_packs <= 0)) {
      setError("Add at least one medicine and enter a valid quantity before saving");
      return null;
    }
    setSaving(true);
    setError("");
    setMessage("");
    try {
      const response = await fetch(
        `${API}/api/purchase-orders${draftId ? `/${draftId}` : ""}`,
        {
          method: draftId ? "PUT" : "POST",
          headers: headers(true),
          body: JSON.stringify({
            lines: lines.map((line) => ({
              medicine_id: line.medicine_id,
              quantity_packs: line.quantity_packs,
            })),
          }),
        },
      );
      if (response.status === 401) {
        onUnauthorized();
        return null;
      }
      if (!response.ok) throw new Error(await errorMessage(response));
      const order: PurchaseOrder = await response.json();
      setDraftId(order.id);
      setSelectedDraftId(order.id);
      setOrderNumber(order.order_number);
      setLines(order.lines);
      await loadOrders();
      setMessage(`Draft ${order.order_number} saved`);
      return order;
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to save purchase order");
      return null;
    } finally {
      setSaving(false);
    }
  };

  const openDraft = async () => {
    if (!selectedDraftId) return;
    setError("");
    try {
      const response = await fetch(`${API}/api/purchase-orders/${selectedDraftId}`, {
        headers: headers(),
      });
      if (response.status === 401) {
        onUnauthorized();
        return;
      }
      if (!response.ok) throw new Error(await errorMessage(response));
      const order: PurchaseOrder = await response.json();
      setDraftId(order.id);
      setOrderNumber(order.order_number);
      setLines(order.lines);
      setMessage(`Opened ${order.order_number}`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to open saved purchase order");
    }
  };

  const deleteDraft = async () => {
    if (!selectedDraftId) return;
    const order = savedOrders.find((saved) => saved.id === selectedDraftId);
    if (!window.confirm(`Delete saved draft ${order?.order_number || "purchase order"}?`)) return;
    setError("");
    try {
      const response = await fetch(`${API}/api/purchase-orders/${selectedDraftId}`, {
        method: "DELETE",
        headers: headers(),
      });
      if (response.status === 401) {
        onUnauthorized();
        return;
      }
      if (!response.ok) throw new Error(await errorMessage(response));
      const deletedId = selectedDraftId;
      setSavedOrders((current) => current.filter((saved) => saved.id !== deletedId));
      setSelectedDraftId("");
      if (draftId === deletedId) {
        setLines([]);
        setDraftId("");
        setOrderNumber("");
      }
      setMessage(`Draft ${order?.order_number || ""} deleted`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to delete saved draft");
    }
  };

  const exportOrder = async () => {
    const order = await saveDraft();
    if (!order) return;
    try {
      const response = await fetch(`${API}/api/purchase-orders/${order.id}/export.xlsx`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (response.status === 401) {
        onUnauthorized();
        return;
      }
      if (!response.ok) throw new Error(await errorMessage(response));
      const blob = await response.blob();
      const filename = `purchase-order-${order.order_number}.xlsx`;
      await saveWorkbook(blob, filename);
      setMessage("Purchase order Excel file is ready");
    } catch (reason) {
      if (reason instanceof DOMException && reason.name === "AbortError") return;
      setError(reason instanceof Error ? reason.message : "Unable to export purchase order");
    }
  };

  const totalPacks = lines.reduce((total, line) => total + line.quantity_packs, 0);

  return (
    <div className="purchase-order-module">
      <section className="card-form purchase-order-entry">
        <h3>Medicine search and order entry</h3>
        <form
          className="purchase-order-entry-row"
          onSubmit={(event) => {
            event.preventDefault();
            addSelectedMedicine();
          }}
        >
          <label>
            Find medicine
            <input
              ref={medicineInput}
              role="combobox"
              aria-label="Find medicine"
              aria-autocomplete="list"
              aria-expanded={matches.length > 0}
              aria-controls="medicine-search-results"
              aria-activedescendant={matches[activeMatch] ? `medicine-option-${matches[activeMatch].id}` : undefined}
              autoComplete="off"
              placeholder="Brand, generic, ingredient, or medicine name"
              value={query}
              onChange={(event) => {
                setSelectedMedicine(null);
                setQuery(event.target.value);
              }}
              onKeyDown={(event) => {
                if (event.key === "ArrowDown" && matches.length) {
                  event.preventDefault();
                  setActiveMatch((index) => (index + 1) % matches.length);
                } else if (event.key === "ArrowUp" && matches.length) {
                  event.preventDefault();
                  setActiveMatch((index) => (index - 1 + matches.length) % matches.length);
                } else if (event.key === "Enter" && matches.length) {
                  event.preventDefault();
                  chooseMedicine(matches[activeMatch]);
                } else if (event.key === "Escape") {
                  setMatches([]);
                }
              }}
            />
            {matches.length > 0 && (
              <div id="medicine-search-results" className="medicine-search-results" role="listbox">
                {matches.map((medicine, index) => (
                  <div
                    id={`medicine-option-${medicine.id}`}
                    key={medicine.id}
                    role="option"
                    aria-selected={activeMatch === index}
                    className={activeMatch === index ? "medicine-option active" : "medicine-option"}
                    onMouseDown={(event) => event.preventDefault()}
                    onClick={() => chooseMedicine(medicine)}
                  >
                    <strong>{medicine.brand_name}</strong>
                    <span>
                      {[medicine.generic_name, medicine.active_ingredient, medicine.strength, medicine.dosage_form]
                        .filter(Boolean)
                        .join(" | ")}
                    </span>
                    {medicine.pack_size && <small>Pack: {medicine.pack_size}</small>}
                  </div>
                ))}
              </div>
            )}
          </label>
          <label>
            Number of Packs
            <input
              ref={packsInput}
              aria-label="Number of Packs"
              type="number"
              min="1"
              max="1000000"
              step="1"
              value={packs}
              onChange={(event) => setPacks(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") {
                  event.preventDefault();
                  addSelectedMedicine();
                }
              }}
            />
          </label>
          <button type="submit" className="primary-button">Add medicine</button>
        </form>
        {selectedMedicine && (
          <p className="purchase-selected-medicine">
            Selected: <strong>{selectedMedicine.brand_name}</strong>
          </p>
        )}
        {error && <p className="medicine-error" role="alert">{error}</p>}
        {message && <p className="medicine-success" role="status">{message}</p>}
      </section>

      <section className="data-card">
        <div className="purchase-order-heading">
          <div>
            <h3>Purchase order list</h3>
            <p>{orderNumber ? `Draft ${orderNumber}` : "Unsaved purchase order"}</p>
          </div>
          <strong aria-live="polite">Total packs: {totalPacks}</strong>
        </div>
        <div className="medicine-table-wrap">
          <table className="medicine-table purchase-order-table">
            <thead>
              <tr>
                <th scope="col">S/N</th>
                <th scope="col">Medicine name</th>
                <th scope="col">Generic name</th>
                <th scope="col">Pack size</th>
                <th scope="col">Number of packs</th>
                <th scope="col"><span className="visually-hidden">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {lines.map((line, index) => (
                <tr key={line.medicine_id || line.id}>
                  <td>{index + 1}</td>
                  <td>{line.brand_name}</td>
                  <td>{line.generic_name || "-"}</td>
                  <td>{line.pack_size || "-"}</td>
                  <td>
                    <input
                      aria-label={`Packs for ${line.brand_name}`}
                      type="number"
                      min="1"
                      max="1000000"
                      step="1"
                      value={line.quantity_packs}
                      onChange={(event) => {
                        const quantity = Number(event.target.value);
                        setLines((current) =>
                          current.map((row) =>
                            row.id === line.id ? { ...row, quantity_packs: quantity } : row,
                          ),
                        );
                      }}
                    />
                  </td>
                  <td>
                    <button
                      type="button"
                      className="text-button danger-text"
                      aria-label={`Remove ${line.brand_name}`}
                      onClick={() => setLines((current) => current.filter((row) => row.id !== line.id))}
                    >
                      Remove
                    </button>
                  </td>
                </tr>
              ))}
              {lines.length === 0 && (
                <tr><td colSpan={6} className="empty-row">Search for a medicine to begin this order.</td></tr>
              )}
            </tbody>
            <tfoot>
              <tr>
                <th scope="row" colSpan={4}>Total number of packs</th>
                <td>{totalPacks}</td>
                <td />
              </tr>
            </tfoot>
          </table>
        </div>
        <div className="purchase-order-actions">
          <button type="button" className="primary-button" disabled={saving || !lines.length} onClick={() => void saveDraft()}>
            {saving ? "Saving..." : "Save draft"}
          </button>
          <button type="button" disabled={saving || !lines.length} onClick={() => void exportOrder()}>
            Export to Excel
          </button>
          <button type="button" className="secondary-button" disabled={!lines.length} onClick={() => clearDraft()}>
            Clear all
          </button>
        </div>
      </section>

      <section className="data-card saved-order-card">
        <h3>Saved purchase orders</h3>
        <div className="saved-order-controls">
          <label>
            Draft order
            <select
              aria-label="Saved purchase order"
              value={selectedDraftId}
              onChange={(event) => setSelectedDraftId(event.target.value)}
            >
              <option value="">Select a saved draft</option>
              {savedOrders.map((order) => (
                <option key={order.id} value={order.id}>
                  {order.order_number} · {order.total_packs} packs
                </option>
              ))}
            </select>
          </label>
          <button type="button" disabled={!selectedDraftId} onClick={() => void openDraft()}>
            Open draft
          </button>
          <button type="button" className="text-button danger-text" disabled={!selectedDraftId} onClick={() => void deleteDraft()}>
            Delete draft
          </button>
        </div>
      </section>
    </div>
  );
}
