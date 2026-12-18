import { useEffect, useMemo, useRef, useState } from "react";
import API from "./api";
import { saveWorkbook } from "./saveWorkbook";
import AutocompleteInput, { highlightMatches } from "./AutocompleteInput";

type Props = {
  token: string;
  onUnauthorized: () => void;
};

type Patient = {
  id: string;
  code: string;
  full_name: string;
  phone: string | null;
  total_credit_minor?: number;
  paid_minor?: number;
  outstanding_minor?: number;
};

type Medicine = {
  id: string;
  brand_name: string;
  generic_name: string | null;
  active_ingredient: string | null;
  strength: string | null;
  dosage_form: string | null;
  pack_size: string | null;
};

type CreditProduct = {
  id: string;
  medicine_id: string | null;
  description: string;
  quantity: number;
  unit_price_minor: number;
  line_total_minor: number;
};

type CreditPaymentAllocation = {
  transaction_number: string;
  amount_minor: number;
};

type CreditPayment = {
  id: string;
  payment_number: string;
  patient_id: string;
  patient_name: string;
  patient_code: string;
  patient_phone: string | null;
  amount_minor: number;
  payment_date: string;
  payment_method: string;
  reference: string | null;
  notes: string | null;
  created_at: string;
  allocations: CreditPaymentAllocation[];
  outstanding_minor: number;
};

type CreditTransaction = {
  id: string;
  transaction_number: string;
  patient_id: string;
  patient_name: string;
  patient_code: string;
  patient_phone: string | null;
  created_at: string;
  currency: string;
  total_minor: number;
  paid_minor: number;
  outstanding_minor: number;
  status: "unpaid" | "partially_paid" | "paid";
  products: CreditProduct[];
  payments: Array<{
    id: string;
    payment_number: string;
    payment_date: string;
    amount_minor: number;
    payment_method: string;
    reference: string | null;
    notes: string | null;
  }>;
};

type CreditSummary = {
  total_credit_sales_minor: number;
  total_payments_received_minor: number;
  total_outstanding_minor: number;
  patients_with_outstanding: number;
};

type CreditLedgerEntry = {
  id: string;
  entry_number: string;
  patient_id: string;
  patient_name: string;
  patient_code: string;
  patient_phone: string | null;
  entry_type: string;
  description: string;
  debit_minor: number;
  credit_minor: number;
  payment_method: string | null;
  created_at: string;
  running_balance_minor: number;
};

type Tab = "sale" | "register" | "payment" | "ledger";
type PatientPanel = "sale" | "payment";

const PAGE_SIZE = 100;
const currency = new Intl.NumberFormat("en-SA", {
  style: "currency",
  currency: "SAR",
  currencyDisplay: "code",
});
const money = (minor: number) => currency.format(minor / 100);
const today = () => new Date().toISOString().slice(0, 10);

async function readError(response: Response) {
  const body = await response.json().catch(() => null);
  return typeof body?.detail === "string" ? body.detail : `Request failed (${response.status})`;
}

export default function PatientCreditManagement({ token, onUnauthorized }: Props) {
  const [activeTab, setActiveTab] = useState<Tab>("sale");
  const [summary, setSummary] = useState<CreditSummary>({
    total_credit_sales_minor: 0,
    total_payments_received_minor: 0,
    total_outstanding_minor: 0,
    patients_with_outstanding: 0,
  });
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const [salePatientQuery, setSalePatientQuery] = useState("");
  const [salePatient, setSalePatient] = useState<Patient | null>(null);
  const [showNewPatient, setShowNewPatient] = useState(false);
  const [newPatientName, setNewPatientName] = useState("");
  const [newPatientPhone, setNewPatientPhone] = useState("");
  const [medicineQuery, setMedicineQuery] = useState("");
  const [selectedMedicine, setSelectedMedicine] = useState<Medicine | null>(null);
  const [saleQuantity, setSaleQuantity] = useState("1");
  const [salePrice, setSalePrice] = useState("");
  const [saleLines, setSaleLines] = useState<Array<{
    medicine: Medicine;
    quantity: number;
    unitPriceMinor: number;
  }>>([]);

  const [registerSearch, setRegisterSearch] = useState("");
  const [registerStatus, setRegisterStatus] = useState("");
  const [registerFrom, setRegisterFrom] = useState("");
  const [registerTo, setRegisterTo] = useState("");
  const [registerPage, setRegisterPage] = useState(0);
  const [registerTotal, setRegisterTotal] = useState(0);
  const [registerRows, setRegisterRows] = useState<CreditTransaction[]>([]);
  const [selectedTransaction, setSelectedTransaction] = useState<CreditTransaction | null>(null);

  const [paymentPatientQuery, setPaymentPatientQuery] = useState("");
  const [paymentPatient, setPaymentPatient] = useState<Patient | null>(null);
  const [patientTransactions, setPatientTransactions] = useState<CreditTransaction[]>([]);
  const [paymentAmount, setPaymentAmount] = useState("");
  const [paymentDate, setPaymentDate] = useState(today());
  const [paymentMethod, setPaymentMethod] = useState("cash");
  const [paymentReference, setPaymentReference] = useState("");
  const [paymentNotes, setPaymentNotes] = useState("");
  const [paymentAllocation, setPaymentAllocation] = useState("fifo");
  const [lastPayment, setLastPayment] = useState<CreditPayment | null>(null);

  const [ledgerSearch, setLedgerSearch] = useState("");
  const [ledgerType, setLedgerType] = useState("");
  const [ledgerMethod, setLedgerMethod] = useState("");
  const [ledgerFrom, setLedgerFrom] = useState("");
  const [ledgerTo, setLedgerTo] = useState("");
  const [ledgerPage, setLedgerPage] = useState(0);
  const [ledgerTotal, setLedgerTotal] = useState(0);
  const [ledgerRows, setLedgerRows] = useState<CreditLedgerEntry[]>([]);
  const [printMode, setPrintMode] = useState<"sale" | "payment" | "ledger" | "">("");

  const registerRequest = useRef(0);
  const ledgerRequest = useRef(0);
  const saleIdempotencyKey = useRef("");
  const paymentIdempotencyKey = useRef("");

  const headers = (json = false): HeadersInit => ({
    Authorization: `Bearer ${token}`,
    ...(json ? { "Content-Type": "application/json" } : {}),
  });

  const request = async (path: string, init?: RequestInit) => {
    const response = await fetch(`${API}${path}`, {
      ...init,
      headers: { ...headers(), ...(init?.headers || {}) },
    });
    if (response.status === 401) {
      onUnauthorized();
      throw new Error("Your session expired. Sign in again to continue.");
    }
    if (!response.ok) throw new Error(await readError(response));
    return response;
  };

  const searchCreditPatients = async (query: string, signal: AbortSignal) => {
    const params = new URLSearchParams({ search: query, limit: "20" });
    const response = await request(`/api/credit/patients?${params}`, { signal });
    return response.json() as Promise<Patient[]>;
  };

  const searchCreditMedicines = async (query: string, signal: AbortSignal) => {
    const params = new URLSearchParams({ search: query, limit: "20" });
    const response = await request(`/api/medicines?${params}`, { signal });
    return response.json() as Promise<Medicine[]>;
  };

  const searchRegisterSales = async (query: string, signal: AbortSignal) => {
    const params = new URLSearchParams({ search: query, limit: "20" });
    if (registerStatus) params.set("status", registerStatus);
    if (registerFrom) params.set("date_from", registerFrom);
    if (registerTo) params.set("date_to", registerTo);
    const response = await request(`/api/credit/sales?${params}`, { signal });
    const result = await response.json();
    return result.items as CreditTransaction[];
  };

  const searchLedgerEntries = async (query: string, signal: AbortSignal) => {
    const params = new URLSearchParams({ search: query, limit: "20" });
    if (ledgerType) params.set("entry_type", ledgerType);
    if (ledgerMethod) params.set("payment_method", ledgerMethod);
    if (ledgerFrom) params.set("date_from", ledgerFrom);
    if (ledgerTo) params.set("date_to", ledgerTo);
    const response = await request(`/api/credit/ledger?${params}`, { signal });
    const result = await response.json();
    return result.items as CreditLedgerEntry[];
  };

  const loadSummary = async () => {
    try {
      const response = await request("/api/credit/summary");
      setSummary(await response.json());
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to load credit summary");
    }
  };

  const loadRegister = async (page = registerPage) => {
    const requestId = ++registerRequest.current;
    const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(page * PAGE_SIZE) });
    if (registerSearch.trim()) params.set("search", registerSearch.trim());
    if (registerStatus) params.set("status", registerStatus);
    if (registerFrom) params.set("date_from", registerFrom);
    if (registerTo) params.set("date_to", registerTo);
    try {
      const response = await request(`/api/credit/sales?${params}`);
      const result = await response.json();
      if (requestId === registerRequest.current) {
        setRegisterRows(result.items);
        setRegisterTotal(result.total);
      }
    } catch (reason) {
      if (requestId === registerRequest.current) {
        setError(reason instanceof Error ? reason.message : "Unable to load the credit sales register");
      }
    }
  };

  const loadLedger = async (page = ledgerPage) => {
    const requestId = ++ledgerRequest.current;
    const params = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(page * PAGE_SIZE) });
    if (ledgerSearch.trim()) params.set("search", ledgerSearch.trim());
    if (ledgerType) params.set("entry_type", ledgerType);
    if (ledgerMethod) params.set("payment_method", ledgerMethod);
    if (ledgerFrom) params.set("date_from", ledgerFrom);
    if (ledgerTo) params.set("date_to", ledgerTo);
    try {
      const response = await request(`/api/credit/ledger?${params}`);
      const result = await response.json();
      if (requestId === ledgerRequest.current) {
        setLedgerRows(result.items);
        setLedgerTotal(result.total);
      }
    } catch (reason) {
      if (requestId === ledgerRequest.current) {
        setError(reason instanceof Error ? reason.message : "Unable to load credit entries");
      }
    }
  };

  const loadPatientHistory = async (patientId: string) => {
    try {
      const response = await request(`/api/credit/patients/${patientId}`);
      const result = await response.json();
      setPaymentPatient({
        ...result.patient,
        total_credit_minor: result.total_credit_minor,
        paid_minor: result.total_paid_minor,
        outstanding_minor: result.outstanding_minor,
      });
      setPatientTransactions(result.transactions);
      setPaymentPatientQuery(result.patient.full_name);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to load this patient's credit history");
    }
  };

  useEffect(() => {
    void loadSummary();
  }, [token]);

  useEffect(() => {
    if (activeTab !== "register") return;
    const timer = window.setTimeout(() => void loadRegister(0), 160);
    return () => window.clearTimeout(timer);
  }, [activeTab, registerSearch, registerStatus, registerFrom, registerTo, token]);

  useEffect(() => {
    if (activeTab !== "ledger") return;
    const timer = window.setTimeout(() => void loadLedger(0), 160);
    return () => window.clearTimeout(timer);
  }, [activeTab, ledgerSearch, ledgerType, ledgerMethod, ledgerFrom, ledgerTo, token]);

  const saleTotal = useMemo(
    () => saleLines.reduce((sum, line) => sum + line.quantity * line.unitPriceMinor, 0),
    [saleLines],
  );
  const selectedPaymentTransaction = patientTransactions.find(
    (transaction) => transaction.id === paymentAllocation,
  );
  const patientOutstanding = paymentPatient
    ? paymentPatient.outstanding_minor ?? patientTransactions.reduce((sum, transaction) => sum + transaction.outstanding_minor, 0)
    : 0;
  const patientPaid = paymentPatient
    ? paymentPatient.paid_minor ?? patientTransactions.reduce((sum, transaction) => sum + transaction.paid_minor, 0)
    : 0;
  const patientCreditTotal = paymentPatient
    ? paymentPatient.total_credit_minor ?? patientTransactions.reduce((sum, transaction) => sum + transaction.total_minor, 0)
    : 0;

  const addSaleLine = () => {
    if (!selectedMedicine) {
      setError("Search and select a medicine first.");
      return;
    }
    const quantity = Number(saleQuantity);
    const unitPriceMinor = Math.round(Number(salePrice) * 100);
    if (!Number.isSafeInteger(quantity) || quantity <= 0 || quantity > 1_000_000) {
      setError("Enter a whole quantity between 1 and 1,000,000.");
      return;
    }
    if (!Number.isSafeInteger(unitPriceMinor) || unitPriceMinor < 0) {
      setError("Enter a valid selling price in SAR.");
      return;
    }
    setSaleLines((current) => [
      ...current,
      { medicine: selectedMedicine, quantity, unitPriceMinor },
    ]);
    saleIdempotencyKey.current = "";
    setSelectedMedicine(null);
    setMedicineQuery("");
    setSaleQuantity("1");
    setSalePrice("");
    setError("");
  };

  const saveCreditSale = async () => {
    if (!salePatient) {
      setError("Select an existing patient before saving a credit sale.");
      return;
    }
    if (!saleLines.length || saleTotal <= 0) {
      setError("Add at least one product with a positive total.");
      return;
    }
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const response = await request("/api/credit/sales", {
        method: "POST",
        headers: headers(true),
        body: JSON.stringify({
          patient_id: salePatient.id,
          idempotency_key:
            saleIdempotencyKey.current || (saleIdempotencyKey.current = crypto.randomUUID()),
          lines: saleLines.map((line) => ({
            medicine_id: line.medicine.id,
            quantity: line.quantity,
            unit_price_minor: line.unitPriceMinor,
          })),
        }),
      });
      const transaction: CreditTransaction = await response.json();
      setMessage(`Credit sale ${transaction.transaction_number} saved for ${money(transaction.total_minor)}.`);
      setSaleLines([]);
      setSalePatient(null);
      setSalePatientQuery("");
      saleIdempotencyKey.current = "";
      setSelectedTransaction(transaction);
      await Promise.all([loadSummary(), loadRegister(0)]);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to save the credit sale");
    } finally {
      setBusy(false);
    }
  };

  const createCreditPatient = async (event: React.FormEvent) => {
    event.preventDefault();
    setError("");
    try {
      const response = await request("/api/patients", {
        method: "POST",
        headers: headers(true),
        body: JSON.stringify({
          full_name: newPatientName.trim(),
          phone: newPatientPhone.trim() || null,
          primary_language: "English",
          marketing_consent: false,
        }),
      });
      const patient: Patient = await response.json();
      saleIdempotencyKey.current = "";
      setSalePatient(patient);
      setSalePatientQuery(patient.full_name);
      setShowNewPatient(false);
      setNewPatientName("");
      setNewPatientPhone("");
      setMessage(`Patient ${patient.full_name} registered.`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to register patient");
    }
  };

  const cancelCreditSale = () => {
    setSaleLines([]);
    saleIdempotencyKey.current = "";
    setSalePatient(null);
    setSalePatientQuery("");
    setShowNewPatient(false);
    setNewPatientName("");
    setNewPatientPhone("");
    setSelectedMedicine(null);
    setMedicineQuery("");
    setSaleQuantity("1");
    setSalePrice("");
    setError("");
    setMessage("");
  };

  const processPayment = async () => {
    if (!paymentPatient) {
      setError("Select a patient before processing payment.");
      return;
    }
    const amountMinor = Math.round(Number(paymentAmount) * 100);
    if (!Number.isSafeInteger(amountMinor) || amountMinor <= 0) {
      setError("Enter a payment amount greater than SAR 0.00.");
      return;
    }
    if (amountMinor > patientOutstanding) {
      setError(`Payment cannot exceed the current outstanding balance of ${money(patientOutstanding)}.`);
      return;
    }
    if (paymentAllocation !== "fifo" && selectedPaymentTransaction && amountMinor > selectedPaymentTransaction.outstanding_minor) {
      setError("Payment cannot exceed the selected transaction's outstanding balance.");
      return;
    }
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const response = await request("/api/credit/payments", {
        method: "POST",
        headers: headers(true),
        body: JSON.stringify({
          patient_id: paymentPatient.id,
          idempotency_key:
            paymentIdempotencyKey.current || (paymentIdempotencyKey.current = crypto.randomUUID()),
          amount_minor: amountMinor,
          payment_date: paymentDate,
          payment_method: paymentMethod,
          credit_transaction_id: paymentAllocation === "fifo" ? null : paymentAllocation,
          allocate_fifo: paymentAllocation === "fifo",
          reference: paymentReference || null,
          notes: paymentNotes || null,
        }),
      });
      const payment: CreditPayment = await response.json();
      setLastPayment(payment);
      paymentIdempotencyKey.current = "";
      setMessage(`Payment ${payment.payment_number} received: ${money(payment.amount_minor)}.`);
      setPaymentAmount("");
      setPaymentReference("");
      setPaymentNotes("");
      setPaymentAllocation("fifo");
      await Promise.all([loadSummary(), loadPatientHistory(payment.patient_id), loadLedger(0)]);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to process payment");
    } finally {
      setBusy(false);
    }
  };

  const loadTransactionDetail = async (transactionId: string) => {
    try {
      const response = await request(`/api/credit/sales/${transactionId}`);
      setSelectedTransaction(await response.json());
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to load credit sale details");
    }
  };

  const exportWorkbook = async (path: string, filename: string) => {
    setError("");
    try {
      const response = await request(path);
      await saveWorkbook(await response.blob(), filename);
      setMessage(`${filename} exported.`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to export credit records");
    }
  };

  const printReceipt = (mode: "sale" | "payment") => {
    setPrintMode(mode);
    window.setTimeout(() => window.print(), 50);
  };

  const printLedger = () => {
    setPrintMode("ledger");
    window.setTimeout(() => window.print(), 50);
  };

  const printHistoricalPayment = async (paymentId: string) => {
    try {
      const response = await request(`/api/credit/payments/${paymentId}`);
      setLastPayment(await response.json());
      printReceipt("payment");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to load payment receipt");
    }
  };

  useEffect(() => {
    const clearPrintMode = () => setPrintMode("");
    window.addEventListener("afterprint", clearPrintMode);
    return () => window.removeEventListener("afterprint", clearPrintMode);
  }, []);

  const searchPatients = (panel: PatientPanel) => {
    const value = panel === "sale" ? salePatientQuery : paymentPatientQuery;
    const onChoose = (patient: Patient) => {
      if (panel === "sale") {
        saleIdempotencyKey.current = "";
        setSalePatient(patient);
        setSalePatientQuery(patient.full_name);
      } else {
        paymentIdempotencyKey.current = "";
        setPaymentPatient(patient);
        setPaymentPatientQuery(patient.full_name);
        setPatientTransactions([]);
        void loadPatientHistory(patient.id);
      }
    };
    const onClear = () => {
      if (panel === "sale") {
        saleIdempotencyKey.current = "";
        setSalePatient(null);
        setSalePatientQuery("");
      } else {
        paymentIdempotencyKey.current = "";
        setPaymentPatient(null);
        setPaymentPatientQuery("");
        setPatientTransactions([]);
      }
    };
    return (
      <div className="credit-patient-search">
        <AutocompleteInput<Patient>
          label={panel === "sale" ? "Search existing patient" : "Find patient to receive payment"}
          value={value}
          placeholder="Name, mobile, patient ID"
          className="credit-patient-autocomplete"
          search={searchCreditPatients}
          getKey={(patient) => patient.id}
          getLabel={(patient) => patient.full_name}
          onChange={(query) => {
            if (panel === "sale") {
              saleIdempotencyKey.current = "";
              setSalePatient(null);
              setSalePatientQuery(query);
            } else {
              paymentIdempotencyKey.current = "";
              setPaymentPatient(null);
              setPaymentPatientQuery(query);
              setPatientTransactions([]);
            }
          }}
          onSelect={onChoose}
          renderOption={(patient, query) => (
            <>
              <strong>{highlightMatches(patient.full_name, query)}</strong>
              <span>{highlightMatches(patient.code, query)} · {highlightMatches(patient.phone || "No mobile", query)}</span>
              {panel === "payment" && <small>Outstanding {money(patient.outstanding_minor || 0)}</small>}
            </>
          )}
        />
        {panel === "sale" && salePatient && (
          <div className="credit-selected-patient">
            <span><strong>{salePatient.full_name}</strong> · {salePatient.code} · {salePatient.phone || "No mobile"}</span>
            <button type="button" className="credit-link-button" onClick={onClear}>Change</button>
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="patient-credit-module">
      <section className="credit-summary-cards" aria-label="Patient credit summary">
        <article><span>Total credit sales</span><strong>{money(summary.total_credit_sales_minor)}</strong></article>
        <article><span>Total payments received</span><strong>{money(summary.total_payments_received_minor)}</strong></article>
        <article><span>Total outstanding credit</span><strong>{money(summary.total_outstanding_minor)}</strong></article>
        <article><span>Patients with outstanding</span><strong>{summary.patients_with_outstanding.toLocaleString()}</strong></article>
      </section>

      <nav className="credit-tabs" aria-label="Patient credit sections">
        {([
          ["sale", "Credit Sale"],
          ["register", "Credit Register"],
          ["payment", "Pay Credit"],
          ["ledger", "Credit Entries"],
        ] as Array<[Tab, string]>).map(([tab, title]) => (
          <button
            key={tab}
            type="button"
            className={activeTab === tab ? "active" : ""}
            aria-current={activeTab === tab ? "page" : undefined}
            onClick={() => {
              setActiveTab(tab);
              setError("");
              setMessage("");
            }}
          >
            {title}
          </button>
        ))}
      </nav>

      {error && <p className="credit-message error" role="alert">{error}</p>}
      {message && <p className="credit-message success" role="status">{message}</p>}

      {activeTab === "sale" && (
        <section className="credit-panel">
          <div className="credit-section-heading">
            <div><h3>NEW CREDIT SALE</h3><p>Credit sales are posted to POS and the patient receivables ledger.</p></div>
            <strong>Currency: SAR</strong>
          </div>
          <div className="credit-sale-grid">
            <div className="credit-sale-patient">
              {searchPatients("sale")}
              {!salePatient && <button type="button" className="credit-link-button" onClick={() => setShowNewPatient((current) => !current)}>{showNewPatient ? "Cancel new patient" : "Register new patient"}</button>}
              {showNewPatient && (
                <form className="credit-inline-patient-form" onSubmit={(event) => void createCreditPatient(event)}>
                  <label>Full name<input required value={newPatientName} onChange={(event) => setNewPatientName(event.target.value)} placeholder="First and last name" /></label>
                  <label>Mobile<input type="tel" value={newPatientPhone} onChange={(event) => setNewPatientPhone(event.target.value)} /></label>
                  <button type="submit" className="credit-secondary-button">Save patient</button>
                </form>
              )}
            </div>
            <div className="credit-sale-product">
              <AutocompleteInput<Medicine>
                label="Search medicine database"
                value={selectedMedicine ? selectedMedicine.brand_name : medicineQuery}
                placeholder="Brand, generic, ingredient, strength, or form"
                className="credit-medicine-search"
                search={searchCreditMedicines}
                getKey={(medicine) => medicine.id}
                getLabel={(medicine) => medicine.brand_name}
                onChange={(query) => {
                  setSelectedMedicine(null);
                  setMedicineQuery(query);
                }}
                onSelect={(medicine) => {
                  setSelectedMedicine(medicine);
                  setMedicineQuery(medicine.brand_name);
                }}
                renderOption={(medicine, query) => (
                  <>
                    <strong>{highlightMatches(medicine.brand_name, query)}</strong>
                    <span>{[
                      medicine.generic_name,
                      medicine.active_ingredient,
                      medicine.strength,
                      medicine.dosage_form,
                      medicine.pack_size,
                    ].filter(Boolean).join(" · ").split(/(\s+)/).map((part, index) => (
                      <span key={`${part}-${index}`}>{highlightMatches(part, query)}</span>
                    ))}</span>
                  </>
                )}
              />
            </div>
            <label>Quantity<input type="number" min="1" step="1" value={saleQuantity} onChange={(event) => setSaleQuantity(event.target.value)} /></label>
            <label>Unit price (SAR)<input type="number" min="0" step="0.01" value={salePrice} onChange={(event) => setSalePrice(event.target.value)} placeholder="Enter selling price" /></label>
            <button type="button" className="credit-secondary-button" onClick={addSaleLine}>Add product</button>
          </div>

          {salePatient && (
            <div className="credit-patient-detail">
              <span><small>Patient</small><strong>{salePatient.full_name}</strong></span>
              <span><small>Patient ID</small><strong>{salePatient.code}</strong></span>
              <span><small>Mobile</small><strong>{salePatient.phone || "Not recorded"}</strong></span>
            </div>
          )}

          <div className="credit-table-wrap">
            <table className="credit-table credit-sale-table">
              <thead><tr><th>Product</th><th>Quantity</th><th>Unit price (SAR)</th><th>Subtotal (SAR)</th><th>Action</th></tr></thead>
              <tbody>
                {saleLines.map((line, index) => (
                  <tr key={`${line.medicine.id}-${index}`}>
                    <td>{line.medicine.brand_name}<small>{[line.medicine.strength, line.medicine.dosage_form].filter(Boolean).join(" · ")}</small></td>
                    <td>{line.quantity}</td>
                    <td>{money(line.unitPriceMinor)}</td>
                    <td>{money(line.unitPriceMinor * line.quantity)}</td>
                    <td><button type="button" className="credit-link-button danger" onClick={() => { saleIdempotencyKey.current = ""; setSaleLines((current) => current.filter((_, itemIndex) => itemIndex !== index)); }}>Remove</button></td>
                  </tr>
                ))}
                {saleLines.length === 0 && <tr><td colSpan={5} className="credit-empty">Search the medicine database and add one or more products.</td></tr>}
              </tbody>
              <tfoot><tr><th colSpan={3}>TOTAL CREDIT SALE</th><th>{money(saleTotal)}</th><th /></tr></tfoot>
            </table>
          </div>
          <div className="credit-form-actions">
            <button type="button" disabled={busy || !saleLines.length || !salePatient} onClick={() => void saveCreditSale()}>{busy ? "Saving…" : "Save credit sale"}</button>
            <button type="button" className="credit-secondary-button" disabled={busy} onClick={cancelCreditSale}>Cancel</button>
          </div>
        </section>
      )}

      {activeTab === "register" && (
        <section className="credit-panel">
          <div className="credit-section-heading">
            <div><h3>CREDIT SALES REGISTER</h3><p>One row per transaction · {registerTotal.toLocaleString()} matching sales</p></div>
            <button type="button" className="credit-secondary-button" onClick={() => void exportWorkbook("/api/credit/sales/export.xlsx", "skemtron-patient-credit-sales.xlsx")}>Export Excel</button>
          </div>
          <div className="credit-filter-row">
            <AutocompleteInput<CreditTransaction>
              label="Search"
              placeholder="Patient, mobile, transaction, medicine"
              value={registerSearch}
              searchKey={`${registerStatus}|${registerFrom}|${registerTo}`}
              search={searchRegisterSales}
              getKey={(transaction) => transaction.id}
              getLabel={(transaction) => transaction.transaction_number}
              onChange={(value) => { setRegisterSearch(value); setRegisterPage(0); }}
              onSelect={(transaction) => {
                setRegisterSearch(transaction.transaction_number);
                setRegisterPage(0);
                void loadTransactionDetail(transaction.id);
              }}
              renderOption={(transaction, term) => (
                <>
                  <strong>{highlightMatches(transaction.patient_name, term)} · {highlightMatches(transaction.transaction_number, term)}</strong>
                  <span>{transaction.products.map((product) => product.description).join(", ").split(/(\s+)/).map((part, index) => (
                    <span key={`${part}-${index}`}>{highlightMatches(part, term)}</span>
                  ))}</span>
                  <small>{money(transaction.total_minor)} · outstanding {money(transaction.outstanding_minor)}</small>
                </>
              )}
            />
            <label>Status<select value={registerStatus} onChange={(event) => { setRegisterStatus(event.target.value); setRegisterPage(0); }}><option value="">All statuses</option><option value="unpaid">Unpaid</option><option value="partially_paid">Partially paid</option><option value="paid">Paid</option></select></label>
            <label>From<input type="date" value={registerFrom} onChange={(event) => { setRegisterFrom(event.target.value); setRegisterPage(0); }} /></label>
            <label>To<input type="date" value={registerTo} onChange={(event) => { setRegisterTo(event.target.value); setRegisterPage(0); }} /></label>
            <button type="button" className="credit-secondary-button" onClick={() => void loadRegister(0)}>Apply filters</button>
          </div>
          <div className="credit-table-wrap">
            <table className="credit-table">
              <thead><tr><th>Transaction ID</th><th>Date</th><th>Patient / mobile</th><th>Products sold</th><th>Total credit</th><th>Paid</th><th>Outstanding</th><th>Status</th></tr></thead>
              <tbody>
                {registerRows.map((transaction) => (
                  <tr key={transaction.id} onClick={() => void loadTransactionDetail(transaction.id)} className="credit-click-row">
                    <td><button type="button" className="credit-link-button" onClick={(event) => { event.stopPropagation(); void loadTransactionDetail(transaction.id); }}>{transaction.transaction_number}</button></td>
                    <td>{new Date(transaction.created_at).toLocaleDateString()}</td>
                    <td>{transaction.patient_name}<small>{transaction.patient_phone || transaction.patient_code}</small></td>
                    <td className="credit-products-cell">{transaction.products.map((product) => `${product.description} × ${product.quantity}`).join(", ")}</td>
                    <td>{money(transaction.total_minor)}</td><td>{money(transaction.paid_minor)}</td><td>{money(transaction.outstanding_minor)}</td>
                    <td><span className={`credit-status ${transaction.status}`}>{transaction.status.replace("_", " ")}</span></td>
                  </tr>
                ))}
                {registerRows.length === 0 && <tr><td colSpan={8} className="credit-empty">No credit sales match these filters.</td></tr>}
              </tbody>
            </table>
          </div>
          <div className="credit-pagination"><span>Page {registerPage + 1} of {Math.max(1, Math.ceil(registerTotal / PAGE_SIZE))}</span><button type="button" className="credit-secondary-button" disabled={registerPage === 0} onClick={() => { const page = registerPage - 1; setRegisterPage(page); void loadRegister(page); }}>Previous</button><button type="button" className="credit-secondary-button" disabled={(registerPage + 1) * PAGE_SIZE >= registerTotal} onClick={() => { const page = registerPage + 1; setRegisterPage(page); void loadRegister(page); }}>Next</button></div>
          {selectedTransaction && (
            <div className="credit-detail-panel">
              <div className="credit-section-heading"><div><h4>{selectedTransaction.transaction_number}</h4><p>{selectedTransaction.patient_name} · {selectedTransaction.patient_code} · {selectedTransaction.patient_phone || "No mobile"}</p></div><div className="credit-form-actions"><button type="button" className="credit-secondary-button" onClick={() => printReceipt("sale")}>Print receipt</button><button type="button" className="credit-link-button" onClick={() => setSelectedTransaction(null)}>Close</button></div></div>
              <div className="credit-detail-lines">{selectedTransaction.products.map((product) => <div key={product.id}><span>{product.description} × {product.quantity}</span><span>{money(product.unit_price_minor)} each</span><strong>{money(product.line_total_minor)}</strong></div>)}</div>
              <div className="credit-detail-total"><span>Total {money(selectedTransaction.total_minor)}</span><span>Paid {money(selectedTransaction.paid_minor)}</span><strong>Outstanding {money(selectedTransaction.outstanding_minor)}</strong></div>
              {selectedTransaction.payments.length > 0 && <div className="credit-payment-history"><strong>Payment receipts</strong>{selectedTransaction.payments.map((payment) => <button type="button" className="credit-link-button" key={payment.id} onClick={() => void printHistoricalPayment(payment.id)}>{payment.payment_number} · {money(payment.amount_minor)}</button>)}</div>}
            </div>
          )}
        </section>
      )}

      {activeTab === "payment" && (
        <section className="credit-panel">
          <div className="credit-section-heading"><div><h3>PAY CREDIT</h3><p>Record patient receipts and allocate them to open credit sales.</p></div><strong>Currency: SAR</strong></div>
          <div className="credit-payment-layout">
            <div className="credit-payment-left">
              {searchPatients("payment")}
              {paymentPatient && (
                <div className="credit-patient-balance">
                  <div className="credit-patient-detail">
                    <span><small>Patient</small><strong>{paymentPatient.full_name}</strong></span>
                    <span><small>Patient ID</small><strong>{paymentPatient.code}</strong></span>
                    <span><small>Mobile</small><strong>{paymentPatient.phone || "Not recorded"}</strong></span>
                  </div>
                  <div className="credit-balance-strip"><span>Credit purchases <strong>{money(patientCreditTotal)}</strong></span><span>Payments received <strong>{money(patientPaid)}</strong></span><span>Outstanding <strong>{money(patientOutstanding)}</strong></span></div>
                  <div className="credit-table-wrap credit-history-wrap">
                    <table className="credit-table">
                      <thead><tr><th>Transaction</th><th>Date</th><th>Products</th><th>Credit</th><th>Paid</th><th>Remaining</th><th>Receipts</th></tr></thead>
                      <tbody>
                        {patientTransactions.filter((transaction) => transaction.outstanding_minor > 0).map((transaction) => (
                          <tr key={transaction.id}><td>{transaction.transaction_number}</td><td>{new Date(transaction.created_at).toLocaleDateString()}</td><td>{transaction.products.map((product) => `${product.description} × ${product.quantity}`).join(", ")}</td><td>{money(transaction.total_minor)}</td><td>{money(transaction.paid_minor)}</td><td>{money(transaction.outstanding_minor)}</td><td>{transaction.payments.map((payment) => <button type="button" className="credit-link-button" key={payment.id} onClick={() => void printHistoricalPayment(payment.id)}>{payment.payment_number}</button>)}</td></tr>
                        ))}
                        {patientTransactions.every((transaction) => transaction.outstanding_minor === 0) && <tr><td colSpan={7} className="credit-empty">This patient has no outstanding credit.</td></tr>}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </div>
            <form className="credit-payment-form" onSubmit={(event) => { event.preventDefault(); void processPayment(); }}>
              <h4>Payment details</h4>
              <label>Patient<input readOnly value={paymentPatient?.full_name || ""} placeholder="Select a patient above" /></label>
              <label>Outstanding balance<input readOnly value={money(patientOutstanding)} /></label>
              <label>Payment amount (SAR)<input type="number" min="0.01" max={patientOutstanding / 100} step="0.01" required value={paymentAmount} onChange={(event) => { paymentIdempotencyKey.current = ""; setPaymentAmount(event.target.value); }} /></label>
              <label>Payment date<input type="date" required value={paymentDate} onChange={(event) => { paymentIdempotencyKey.current = ""; setPaymentDate(event.target.value); }} /></label>
              <label>Payment method<select value={paymentMethod} onChange={(event) => { paymentIdempotencyKey.current = ""; setPaymentMethod(event.target.value); }}><option value="cash">Cash</option><option value="card">Card</option><option value="bank_transfer">Bank transfer</option><option value="other">Other</option></select></label>
              <label>Allocate payment<select value={paymentAllocation} onChange={(event) => { paymentIdempotencyKey.current = ""; setPaymentAllocation(event.target.value); }}><option value="fifo">Oldest outstanding first (FIFO)</option>{patientTransactions.filter((transaction) => transaction.outstanding_minor > 0).map((transaction) => <option key={transaction.id} value={transaction.id}>{transaction.transaction_number} · Remaining {money(transaction.outstanding_minor)}</option>)}</select></label>
              <label>Reference<input maxLength={200} value={paymentReference} onChange={(event) => { paymentIdempotencyKey.current = ""; setPaymentReference(event.target.value); }} placeholder="Optional receipt or reference number" /></label>
              <label>Notes<textarea rows={2} maxLength={2000} value={paymentNotes} onChange={(event) => { paymentIdempotencyKey.current = ""; setPaymentNotes(event.target.value); }} /></label>
              <button type="submit" disabled={busy || !paymentPatient || patientOutstanding <= 0}>{busy ? "Processing…" : "Process payment"}</button>
              {lastPayment && <button type="button" className="credit-secondary-button" onClick={() => printReceipt("payment")}>Print payment receipt · {lastPayment.payment_number}</button>}
            </form>
          </div>
        </section>
      )}

      {activeTab === "ledger" && (
        <section className="credit-panel">
          <div className="credit-section-heading">
            <div><h3>CREDIT ENTRIES</h3><p>Permanent audit ledger · {ledgerTotal.toLocaleString()} matching entries</p></div>
            <div className="credit-form-actions">
              <button type="button" className="credit-secondary-button" onClick={() => void exportWorkbook("/api/credit/ledger/export.xlsx", "skemtron-patient-credit-ledger.xlsx")}>Export Excel</button>
              <button type="button" className="credit-secondary-button" disabled={!ledgerRows.length} onClick={printLedger}>Print current page</button>
            </div>
          </div>
          <div className="credit-filter-row">
            <AutocompleteInput<CreditLedgerEntry>
              label="Patient / entry search"
              placeholder="Patient, mobile, entry, description"
              value={ledgerSearch}
              searchKey={`${ledgerType}|${ledgerMethod}|${ledgerFrom}|${ledgerTo}`}
              search={searchLedgerEntries}
              getKey={(entry) => entry.id}
              getLabel={(entry) => entry.entry_number}
              onChange={(value) => { setLedgerSearch(value); setLedgerPage(0); }}
              onSelect={(entry) => {
                setLedgerSearch(entry.entry_number);
                setLedgerPage(0);
              }}
              renderOption={(entry, term) => (
                <>
                  <strong>{highlightMatches(entry.patient_name, term)} · {highlightMatches(entry.entry_number, term)}</strong>
                  <span>{highlightMatches(entry.description, term)}</span>
                  <small>{entry.entry_type.replaceAll("_", " ")} · {money(entry.debit_minor || entry.credit_minor)}</small>
                </>
              )}
            />
            <label>Type<select value={ledgerType} onChange={(event) => { setLedgerType(event.target.value); setLedgerPage(0); }}><option value="">All types</option><option value="credit_sale">Credit sale</option><option value="credit_payment">Credit payment</option><option value="credit_adjustment">Credit adjustment</option></select></label>
            <label>Payment method<select value={ledgerMethod} onChange={(event) => { setLedgerMethod(event.target.value); setLedgerPage(0); }}><option value="">All methods</option><option value="cash">Cash</option><option value="card">Card</option><option value="bank_transfer">Bank transfer</option><option value="other">Other</option></select></label>
            <label>From<input type="date" value={ledgerFrom} onChange={(event) => { setLedgerFrom(event.target.value); setLedgerPage(0); }} /></label>
            <label>To<input type="date" value={ledgerTo} onChange={(event) => { setLedgerTo(event.target.value); setLedgerPage(0); }} /></label>
            <button type="button" className="credit-secondary-button" onClick={() => void loadLedger(0)}>Apply filters</button>
          </div>
          <div className="credit-table-wrap">
            <table className="credit-table">
              <thead><tr><th>Entry ID</th><th>Date</th><th>Patient</th><th>Type</th><th>Description</th><th>Debit</th><th>Credit</th><th>Running balance</th></tr></thead>
              <tbody>
                {ledgerRows.map((entry) => (
                  <tr key={entry.id}><td>{entry.entry_number}</td><td>{new Date(entry.created_at).toLocaleString()}</td><td>{entry.patient_name}<small>{entry.patient_code} · {entry.patient_phone || "No mobile"}</small></td><td>{entry.entry_type.replaceAll("_", " ")}</td><td>{entry.description}</td><td>{money(entry.debit_minor)}</td><td>{money(entry.credit_minor)}</td><td>{money(entry.running_balance_minor)}</td></tr>
                ))}
                {ledgerRows.length === 0 && <tr><td colSpan={8} className="credit-empty">No ledger entries match these filters.</td></tr>}
              </tbody>
            </table>
          </div>
          <div className="credit-pagination"><span>Page {ledgerPage + 1} of {Math.max(1, Math.ceil(ledgerTotal / PAGE_SIZE))}</span><button type="button" className="credit-secondary-button" disabled={ledgerPage === 0} onClick={() => { const page = ledgerPage - 1; setLedgerPage(page); void loadLedger(page); }}>Previous</button><button type="button" className="credit-secondary-button" disabled={(ledgerPage + 1) * PAGE_SIZE >= ledgerTotal} onClick={() => { const page = ledgerPage + 1; setLedgerPage(page); void loadLedger(page); }}>Next</button></div>
        </section>
      )}

      <div className="credit-print" data-printing={printMode}>
        {printMode === "sale" && selectedTransaction && (
          <article>
            <h1>SKEMTRON PHARMACY</h1><h2>Patient Credit Sale Receipt</h2>
            <p><strong>Transaction:</strong> {selectedTransaction.transaction_number}</p>
            <p><strong>Date:</strong> {new Date(selectedTransaction.created_at).toLocaleString()}</p>
            <p><strong>Patient:</strong> {selectedTransaction.patient_name} · {selectedTransaction.patient_code} · {selectedTransaction.patient_phone || "No mobile"}</p>
            <table><thead><tr><th>Product</th><th>Qty</th><th>Unit price (SAR)</th><th>Subtotal (SAR)</th></tr></thead><tbody>{selectedTransaction.products.map((product) => <tr key={product.id}><td>{product.description}</td><td>{product.quantity}</td><td>{money(product.unit_price_minor)}</td><td>{money(product.line_total_minor)}</td></tr>)}</tbody></table>
            <h3>Total credit: {money(selectedTransaction.total_minor)}</h3><p>Paid: {money(selectedTransaction.paid_minor)} · Outstanding: {money(selectedTransaction.outstanding_minor)}</p>
          </article>
        )}
        {printMode === "ledger" && (
          <article>
            <h1>SKEMTRON PHARMACY</h1><h2>Patient Credit Entries</h2>
            <p>Printed {new Date().toLocaleString()} · Current filtered page</p>
            <table>
              <thead><tr><th>Entry ID</th><th>Date</th><th>Patient</th><th>Type</th><th>Description</th><th>Debit (SAR)</th><th>Credit (SAR)</th><th>Balance (SAR)</th></tr></thead>
              <tbody>{ledgerRows.map((entry) => (
                <tr key={entry.id}>
                  <td>{entry.entry_number}</td><td>{new Date(entry.created_at).toLocaleString()}</td>
                  <td>{entry.patient_name} · {entry.patient_code}</td><td>{entry.entry_type.replaceAll("_", " ")}</td>
                  <td>{entry.description}</td><td>{money(entry.debit_minor)}</td><td>{money(entry.credit_minor)}</td>
                  <td>{money(entry.running_balance_minor)}</td>
                </tr>
              ))}</tbody>
            </table>
          </article>
        )}
        {printMode === "payment" && lastPayment && (
          <article>
            <h1>SKEMTRON PHARMACY</h1><h2>Patient Credit Payment Receipt</h2>
            <p><strong>Payment:</strong> {lastPayment.payment_number}</p><p><strong>Date:</strong> {lastPayment.payment_date}</p>
            <p><strong>Patient:</strong> {lastPayment.patient_name} · {lastPayment.patient_code} · {lastPayment.patient_phone || "No mobile"}</p>
            <p><strong>Amount received:</strong> {money(lastPayment.amount_minor)}</p><p><strong>Method:</strong> {lastPayment.payment_method.replaceAll("_", " ")}</p>
            {lastPayment.reference && <p><strong>Reference:</strong> {lastPayment.reference}</p>}
            <h3>Outstanding after payment: {money(lastPayment.outstanding_minor)}</h3>
            <h4>Allocations</h4><ul>{lastPayment.allocations.map((allocation) => <li key={allocation.transaction_number}>{allocation.transaction_number} · {money(allocation.amount_minor)}</li>)}</ul>
          </article>
        )}
      </div>
    </div>
  );
}
