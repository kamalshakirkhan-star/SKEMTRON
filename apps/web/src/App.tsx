import { useEffect, useRef, useState } from "react";
import MedicineCatalog from "./MedicineCatalog";
import PurchaseOrders from "./PurchaseOrders";
import ClinicalTreatmentReference from "./ClinicalTreatmentReference";
import API from "./api";

type Patient = {
  id: string;
  code: string;
  full_name: string;
  phone?: string | null;
  primary_language: string;
  marketing_consent: boolean;
};

type Supplier = {
  id: string;
  code: string;
  name: string;
  phone?: string | null;
  phone_secondary?: string | null;
  vat_number?: string | null;
  representative_name?: string | null;
  representative_phone?: string | null;
};

type SupplierPaymentRecord = {
  id: string;
  supplier_id: string;
  supplier_name: string;
  supplier_code: string;
  payment_invoice_number: string;
  stock_invoice_number?: string | null;
  amount_paid_minor: number;
  outstanding_minor: number;
  payment_date: string;
  created_at: string;
};

type MonthlySales = {
  month: string;
  label: string;
  cash_minor: number;
  atm_minor: number;
  credit_minor: number;
  total_minor: number;
  sale_count: number;
};

type DashboardAnalytics = {
  patient_language_counts: Record<string, number>;
  monthly_sales: MonthlySales[];
  totals_by_method: {
    cash_minor: number;
    atm_minor: number;
    credit_minor: number;
    total_minor: number;
  };
  average_monthly_minor: number;
  projections: {
    basis_months: number;
    conservative_minor: number;
    expected_minor: number;
    optimistic_minor: number;
  };
};

type CashCloseRecord = {
  id: string;
  session_date: string;
  opening_cash_minor: number;
  expected_cash_minor: number;
  counted_cash_minor: number;
  variance_minor: number;
  cash_sale_minor: number;
  atm_sale_minor: number;
  credit_sale_minor: number;
  total_sale_minor: number;
  expense_minor: number;
  expense_description?: string | null;
  atm_balance_minor: number;
  status: string;
};

type Account = {
  id: string;
  code: string;
  name: string;
  account_type: string;
};

type SyncOperation = {
  id: string;
  idempotency_key: string;
  entity_type: string;
  entity_id: string;
  operation: string;
  status: string;
  retry_count: number;
  last_error?: string | null;
  conflict_details?: string | null;
  applied_at?: string | null;
  created_at?: string;
};

type SyncStatus = {
  online: boolean | null;
  configured: boolean;
  total: number;
  counts: Record<string, number>;
  last_activity: string | null;
  health: "healthy" | "attention";
};

type ModuleName =
  | "Dashboard"
  | "Patients"
  | "Suppliers"
  | "Purchase Orders"
  | "Medicines"
  | "Procurement"
  | "POS"
  | "Accounting"
  | "Reconciliation"
  | "Reports"
  | "SMS"
  | "Sync"
  | "Backup"
  | "OCR"
  | "Clinical Treatment Reference";

const formatMinor = (amount: number) => (amount / 100).toFixed(2);
const TOKEN_EXPIRY_KEY = "skemtron_token_expires_at";

const todayOrdinalLabel = () => {
  const now = new Date();
  const day = now.getDate();
  const ordinal =
    10 <= day % 100 && day % 100 <= 20
      ? "th"
      : ({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[day % 10] || "th";
  return `${now.toLocaleDateString("en-US", { weekday: "long" })}, ${day}${ordinal} ${now.toLocaleDateString("en-US", { month: "short", year: "numeric" })}`;
};

export default function App() {
  const [token, setToken] = useState(localStorage.getItem("skemtron_token") || "");
  const [active, setActive] = useState<ModuleName>("Dashboard");
  const [health, setHealth] = useState<"checking" | "online" | "offline">("checking");
  const wasOnline = useRef(false);
  const [login, setLogin] = useState({ username: "", password: "" });
  const [registerMode, setRegisterMode] = useState(false);
  const [registration, setRegistration] = useState({
    username: "",
    display_name: "",
    password: "",
  });
  const [message, setMessage] = useState("");
  const [patients, setPatients] = useState<Patient[]>([]);
  const [sales, setSales] = useState<Array<{ total_minor: number; payment_method: string }>>([]);
  const [dashboardAnalytics, setDashboardAnalytics] = useState<DashboardAnalytics | null>(null);
  const [patientSearch, setPatientSearch] = useState("");
  const [patientSearchResults, setPatientSearchResults] = useState<Patient[]>([]);
  const [suppliers, setSuppliers] = useState<Supplier[]>([]);
  const [supplierSearch, setSupplierSearch] = useState("");
  const [supplierResults, setSupplierResults] = useState<Supplier[]>([]);
  const [supplierSearchError, setSupplierSearchError] = useState("");
  const [selectedSupplierId, setSelectedSupplierId] = useState("");
  const supplierSearchRequestId = useRef(0);
  const [showOutstandingOnly, setShowOutstandingOnly] = useState(false);
  const [supplierPayments, setSupplierPayments] = useState<SupplierPaymentRecord[]>([]);
  const [supplierPaymentForm, setSupplierPaymentForm] = useState({
    supplier_id: "",
    payment_invoice_number: "",
    stock_invoice_number: "",
    amount_paid: "",
    outstanding: "",
    payment_date: new Date().toISOString().slice(0, 10),
  });
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [patientForm, setPatientForm] = useState({
    full_name: "",
    phone: "",
    primary_language: "English",
    marketing_consent: false,
  });
  const [supplierForm, setSupplierForm] = useState({
    name: "",
    phone: "",
    phone_secondary: "",
    vat_number: "",
    representative_name: "",
    representative_phone: "",
  });
  const [procurementForm, setProcurementForm] = useState({
    supplier_id: "",
    invoice_number: "",
    invoice_date: new Date().toISOString().slice(0, 10),
    due_date: "",
    currency: "PKR",
    description: "",
    quantity: "1",
    line_amount: "",
  });
  const [posForm, setPosForm] = useState({
    patient_id: "",
    receipt_number: "",
    currency: "PKR",
    payment_method: "cash",
    amount_paid: "",
    description: "",
    quantity: "1",
    line_amount: "",
  });
  const [journalForm, setJournalForm] = useState({
    entry_number: "",
    description: "",
    entry_date: new Date().toISOString().slice(0, 10),
    debit_account_id: "",
    credit_account_id: "",
    amount: "",
  });
  const [reconciliationForm, setReconciliationForm] = useState({
    session_date: new Date().toISOString().slice(0, 10),
    opening_cash: "",
    counted_cash: "",
    expense: "",
    expense_description: "",
  });
  const [reconciliationSales, setReconciliationSales] = useState({
    cash_minor: 0,
    atm_minor: 0,
    credit_minor: 0,
    total_sale_minor: 0,
  });
  const [cashSessions, setCashSessions] = useState<CashCloseRecord[]>([]);
  const [smsForm, setSmsForm] = useState({
    name: "",
    pharmacy_name: "Sama Al Dawa Pharmacy, Mushrifa Jeddah",
    English: "Thank you for choosing {pharmacy}. We look forward to serving you again.",
    African: "Thank you for choosing {pharmacy}. We look forward to serving you again.",
    Urdu: "{pharmacy} کو منتخب کرنے کا شکریہ۔ ہم آپ کی دوبارہ خدمت کرنے کے منتظر ہیں۔",
    Bengali: "{pharmacy} বেছে নেওয়ার জন্য ধন্যবাদ। আবার আপনার সেবা করতে পেরে আনন্দিত হব।",
    Arabic: "شكراً لاختيارك {pharmacy}. نتطلع إلى خدمتك مجدداً.",
    Hindi: "{pharmacy} चुनने के लिए धन्यवाद। हम आपकी फिर से सेवा करने के लिए उत्साहित हैं।",
  });
  const [smsPreview, setSmsPreview] = useState<{
    campaign_id: string;
    pharmacy_name: string;
    recipient_count: number;
    estimated_cost_minor: number;
    language_counts: Record<string, number>;
    previews: Array<{ patient_name: string; language: string; message: string }>;
  } | null>(null);
  const [smsReport, setSmsReport] = useState<{
    status: string;
    statuses: Record<string, number>;
    messages: Array<{ patient_name: string; language: string; status: string; error: string | null }>;
  } | null>(null);
  const [ocrText, setOcrText] = useState("");
  const [barcode, setBarcode] = useState("");
  const [workflowMessage, setWorkflowMessage] = useState("");
  const [backupPassphrase, setBackupPassphrase] = useState("");
  const [backupNameSuffix, setBackupNameSuffix] = useState("");
  const [backups, setBackups] = useState<
    Array<{ filename: string; size_bytes: number; created_at: string }>
  >([]);
  const [lastBackup, setLastBackup] = useState<{
    filename: string;
    size_bytes: number;
  } | null>(null);
  const [syncOperations, setSyncOperations] = useState<SyncOperation[]>([]);
  const [syncStatus, setSyncStatus] = useState<SyncStatus | null>(null);
  const [syncSchedule, setSyncSchedule] = useState<{
    enabled: boolean;
    scheduled_time: string;
    timezone_name: string;
    last_run_at: string | null;
    last_run_status: string | null;
  }>({
    enabled: false,
    scheduled_time: "02:00",
    timezone_name: "Asia/Riyadh",
    last_run_at: null,
    last_run_status: null,
  });
  const [syncEntityType, setSyncEntityType] = useState("sale");
  const [syncOperation, setSyncOperation] = useState("post");

  const expireSession = () => {
    localStorage.removeItem("skemtron_token");
    localStorage.removeItem(TOKEN_EXPIRY_KEY);
    setToken("");
    setMessage("Your sign-in has expired. Sign in again to continue; your form entries are preserved.");
  };

  const handleUnauthorized = (response: Response) => {
    if (response.status !== 401) return false;
    expireSession();
    return true;
  };

  const postWorkflow = async (path: string, payload: unknown): Promise<boolean> => {
    setWorkflowMessage("");
    const response = await fetch(`${API}${path}`, {
      method: "POST",
      headers: authHeaders(),
      body: JSON.stringify(payload),
    });
    const result = await response.json();
    if (handleUnauthorized(response)) return false;
    setWorkflowMessage(response.ok ? "Transaction completed" : result.detail || "Transaction failed");
    return response.ok;
  };

  const authHeaders = (): HeadersInit =>
    token ? { Authorization: `Bearer ${token}`, "Content-Type": "application/json" } : {};

  useEffect(() => {
    if (!token) return;
    let active = true;
    const expiresAt = Number(localStorage.getItem(TOKEN_EXPIRY_KEY) || "");
    let expiryTimer: number | undefined;
    if (Number.isFinite(expiresAt) && expiresAt > 0) {
      const remainingMs = expiresAt - Date.now();
      if (remainingMs <= 0) {
        expireSession();
        return;
      }
      expiryTimer = window.setTimeout(expireSession, remainingMs);
    }
    fetch(`${API}/api/auth/me`, {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then((response) => {
        if (active) handleUnauthorized(response);
      })
      .catch(() => undefined);
    return () => {
      active = false;
      if (expiryTimer !== undefined) window.clearTimeout(expiryTimer);
    };
  }, [token]);

  const downloadBackup = async (filename: string) => {
    try {
      const response = await fetch(`${API}/api/backups/${encodeURIComponent(filename)}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!response.ok) {
        setWorkflowMessage("Unable to download backup");
        return;
      }
      const blob = await response.blob();
      const objectUrl = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = objectUrl;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(objectUrl);
    } catch {
      setWorkflowMessage("Unable to download backup");
    }
  };

  const load = async () => {
    try {
      const healthResponse = await fetch(`${API}/api/health`, { cache: "no-store" });
      if (!healthResponse.ok) {
        wasOnline.current = false;
        setHealth("offline");
        return;
      }
      wasOnline.current = true;
      setHealth("online");
      const patientResponse = await fetch(`${API}/api/patients`);
      if (patientResponse.ok) setPatients(await patientResponse.json());
      const supplierResponse = await fetch(`${API}/api/suppliers`);
      if (supplierResponse.ok) setSuppliers(await supplierResponse.json());
      const accountResponse = await fetch(`${API}/api/accounts`);
      if (accountResponse.ok) setAccounts(await accountResponse.json());
      const salesResponse = await fetch(`${API}/api/sales`);
      if (salesResponse.ok) setSales(await salesResponse.json());
      const paymentResponse = await fetch(`${API}/api/supplier-payments`);
      if (paymentResponse.ok) {
        const paymentData = await paymentResponse.json();
        setSupplierPayments(paymentData.suppliers);
      }
      const analyticsResponse = await fetch(`${API}/api/analytics/dashboard`);
      if (analyticsResponse.ok) setDashboardAnalytics(await analyticsResponse.json());
    } catch {
      wasOnline.current = false;
      setHealth("offline");
    }
  };

  const checkConnection = async () => {
    try {
      const response = await fetch(`${API}/api/health`, { cache: "no-store" });
      const isOnline = response.ok;
      const reconnected = isOnline && !wasOnline.current;
      wasOnline.current = isOnline;
      setHealth(isOnline ? "online" : "offline");
      if (reconnected) await load();
    } catch {
      wasOnline.current = false;
      setHealth("offline");
    }
  };

  const findPatients = async (search: string) => {
    setPatientSearch(search);
    if (!search.trim()) {
      setPatientSearchResults([]);
      return;
    }
    try {
      const response = await fetch(
        `${API}/api/patients?search=${encodeURIComponent(search.trim())}`,
      );
      if (response.ok) setPatientSearchResults(await response.json());
      else setPatientSearchResults([]);
    } catch {
      setPatientSearchResults([]);
    }
  };

  const findSuppliers = async (search: string) => {
    setSupplierSearch(search);
    const requestId = ++supplierSearchRequestId.current;
    if (!search.trim()) {
      setSupplierResults([]);
      setSupplierSearchError("");
      setSelectedSupplierId("");
      setSupplierPaymentForm((current) => ({ ...current, supplier_id: "" }));
      return;
    }
    setSupplierSearchError("");
    try {
      const response = await fetch(
        `${API}/api/suppliers?search=${encodeURIComponent(search.trim())}`,
      );
      if (requestId !== supplierSearchRequestId.current) return;
      if (response.ok) {
        const results: Supplier[] = await response.json();
        setSupplierResults(results);
        const supplierId = results.length === 1 ? results[0].id : "";
        setSelectedSupplierId(supplierId);
        setSupplierPaymentForm((current) => ({ ...current, supplier_id: supplierId }));
      } else {
        setSupplierSearchError("Unable to search suppliers. Please try again.");
        setSupplierResults([]);
        setSelectedSupplierId("");
        setSupplierPaymentForm((current) => ({ ...current, supplier_id: "" }));
      }
    } catch {
      if (requestId !== supplierSearchRequestId.current) return;
      setSupplierSearchError("Supplier search is unavailable. Check the system connection and retry.");
      setSupplierResults([]);
      setSelectedSupplierId("");
      setSupplierPaymentForm((current) => ({ ...current, supplier_id: "" }));
    }
  };

  useEffect(() => {
    void load();
    const interval = window.setInterval(() => void checkConnection(), 15000);
    window.addEventListener("online", checkConnection);
    return () => {
      window.clearInterval(interval);
      window.removeEventListener("online", checkConnection);
    };
  }, []);

  const loadSync = async () => {
    try {
      const [statusResponse, operationsResponse, scheduleResponse] = await Promise.all([
        fetch(`${API}/api/sync/status`, { headers: authHeaders() }),
        fetch(`${API}/api/sync/operations`, { headers: authHeaders() }),
        fetch(`${API}/api/sync/schedule`, { headers: authHeaders() }),
      ]);
      if (statusResponse.ok) setSyncStatus(await statusResponse.json());
      if (operationsResponse.ok) setSyncOperations(await operationsResponse.json());
      if (scheduleResponse.ok) setSyncSchedule(await scheduleResponse.json());
    } catch {
      setSyncStatus(null);
    }
  };

  const loadBackups = async () => {
    try {
      const response = await fetch(`${API}/api/backups`, { headers: authHeaders() });
      if (response.ok) setBackups(await response.json());
    } catch {
      setBackups([]);
    }
  };

  const loadReconciliationSales = async (sessionDate: string) => {
    try {
      const response = await fetch(
        `${API}/api/cash-close/summary?session_date=${encodeURIComponent(sessionDate)}`,
      );
      if (!response.ok) {
        const result = await response.json();
        setWorkflowMessage(result.detail || "Unable to load sales for this date");
        return;
      }
      setReconciliationSales(await response.json());
    } catch (error) {
      setWorkflowMessage(error instanceof Error ? error.message : "Unable to load sales for this date");
    }
  };

  const loadCashSessions = async () => {
    try {
      const response = await fetch(`${API}/api/cash-close`);
      if (!response.ok) {
        const result = await response.json();
        setWorkflowMessage(result.detail || "Unable to load cash sessions");
        return;
      }
      setCashSessions(await response.json());
    } catch (error) {
      setWorkflowMessage(error instanceof Error ? error.message : "Unable to load cash sessions");
    }
  };

  useEffect(() => {
    if (active === "Sync") loadSync();
    if (active === "Backup") loadBackups();
    if (active === "Reconciliation") {
      loadReconciliationSales(reconciliationForm.session_date);
      loadCashSessions();
    }
  }, [active, reconciliationForm.session_date]);

  const doLogin = async (event: React.FormEvent) => {
    event.preventDefault();
    setMessage("");
    try {
      const response = await fetch(`${API}/api/auth/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(login),
      });
      if (!response.ok) {
        setMessage(
          response.status === 401
            ? "Invalid username or password"
            : `Sign-in failed (HTTP ${response.status}). Please try again.`,
        );
        return;
      }
      const result = await response.json();
      localStorage.setItem("skemtron_token", result.access_token);
      const expiresInMinutes = Number(result.expires_in_minutes);
      if (Number.isFinite(expiresInMinutes) && expiresInMinutes > 0) {
        localStorage.setItem(
          TOKEN_EXPIRY_KEY,
          String(Date.now() + expiresInMinutes * 60 * 1000),
        );
      } else {
        localStorage.removeItem(TOKEN_EXPIRY_KEY);
      }
      setToken(result.access_token);
    } catch {
      setMessage("Sign-in service is unavailable. Check your connection and try again.");
    }
  };

  const doRegister = async (event: React.FormEvent) => {
    event.preventDefault();
    setMessage("");
    try {
      const response = await fetch(`${API}/api/auth/register`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(registration),
      });
      const result = await response.json().catch(() => null);
      if (!response.ok) {
        setMessage(
          result?.detail ||
            `Account registration failed (HTTP ${response.status}). Please try again.`,
        );
        return;
      }
      setRegisterMode(false);
      setLogin({ username: registration.username, password: registration.password });
      setMessage("Account created. Sign in to continue.");
    } catch {
      setMessage("Registration service is unavailable. Check your connection and try again.");
    }
  };

  const registerPatient = async (event: React.FormEvent) => {
    event.preventDefault();
    const response = await fetch(`${API}/api/patients`, {
      method: "POST",
      headers: authHeaders(),
      body: JSON.stringify({ ...patientForm, phone: patientForm.phone || null }),
    });
    if (!response.ok) {
      const error = await response.json().catch(() => null);
      if (handleUnauthorized(response)) return;
      const detail = Array.isArray(error?.detail)
        ? error.detail.map((item: { msg?: string }) => item.msg).filter(Boolean).join(", ")
        : error?.detail;
      setMessage(detail || "Unable to register patient");
      return;
    }
    const created = await response.json();
    setMessage(`Patient registered successfully with code ${created.code}`);
    if (response.ok) {
      setPatientForm({ full_name: "", phone: "", primary_language: "English", marketing_consent: false });
      await load();
    }
  };

  const registerSupplier = async (event: React.FormEvent) => {
    event.preventDefault();
    const response = await fetch(`${API}/api/suppliers`, {
      method: "POST",
      headers: authHeaders(),
      body: JSON.stringify({ ...supplierForm, phone: supplierForm.phone || null }),
    });
    if (!response.ok) {
      const error = await response.json().catch(() => null);
      if (handleUnauthorized(response)) return;
      const detail = Array.isArray(error?.detail)
        ? error.detail.map((item: { msg?: string }) => item.msg).filter(Boolean).join(", ")
        : error?.detail;
      setMessage(detail || "Unable to register supplier");
      return;
    }
    const created = await response.json();
    setMessage(`Supplier registered successfully with code ${created.code}`);
    setSelectedSupplierId(created.id);
    setSupplierPaymentForm((current) => ({ ...current, supplier_id: created.id }));
    setSupplierForm({
      name: "",
      phone: "",
      phone_secondary: "",
      vat_number: "",
      representative_name: "",
      representative_phone: "",
    });
    await load();
  };

  const recordSupplierPayment = async (event: React.FormEvent) => {
    event.preventDefault();
    const supplierId = supplierPaymentForm.supplier_id || selectedSupplierId;
    if (!supplierId) {
      setWorkflowMessage("Select a supplier before recording a payment");
      return;
    }
    const amountPaid = Math.round(Number(supplierPaymentForm.amount_paid) * 100);
    const outstanding = Math.round(Number(supplierPaymentForm.outstanding) * 100);
    if (amountPaid + outstanding <= 0) {
      setWorkflowMessage("Enter a paid or outstanding amount greater than zero");
      return;
    }
    try {
      const response = await fetch(`${API}/api/supplier-payments`, {
        method: "POST",
        headers: authHeaders(),
        body: JSON.stringify({
          supplier_id: supplierId,
          payment_invoice_number: supplierPaymentForm.payment_invoice_number.trim(),
          stock_invoice_number: supplierPaymentForm.stock_invoice_number.trim() || null,
          amount_paid_minor: amountPaid,
          outstanding_minor: outstanding,
          payment_date: supplierPaymentForm.payment_date,
        }),
      });
      const result = await response.json();
      if (handleUnauthorized(response)) return;
      if (!response.ok) {
        setWorkflowMessage(result.detail || "Unable to record supplier payment");
        return;
      }
      setWorkflowMessage(`Payment ${result.payment_invoice_number} recorded`);
      setSupplierPaymentForm((current) => ({
        ...current,
        payment_invoice_number: "",
        stock_invoice_number: "",
        amount_paid: "",
        outstanding: "",
      }));
      await load();
    } catch (error) {
      setWorkflowMessage(error instanceof Error ? error.message : "Unable to record supplier payment");
    }
  };

  const runOcr = async (file: File) => {
    if (!token) {
      setMessage("Sign in before using OCR");
      return;
    }
    const form = new FormData();
    form.append("file", file);
    try {
      const response = await fetch(`${API}/api/ocr/invoice`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
        body: form,
      });
      const result = await response.json();
      if (!response.ok) {
        setOcrText(result.detail || "OCR failed");
        return;
      }
      setOcrText(result.text || "No text was recognized");
    } catch (error) {
      setOcrText(error instanceof Error ? error.message : "OCR request failed");
    }
  };

  const scanBarcode = async () => {
    const detectorApi = (
      window as Window & {
        BarcodeDetector?: new (options: { formats: string[] }) => {
          detect(source: HTMLVideoElement): Promise<Array<{ rawValue: string }>>;
        };
      }
    ).BarcodeDetector;
    if (!detectorApi) {
      setMessage("Barcode scanning is not supported by this browser");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
      const video = document.createElement("video");
      video.srcObject = stream;
      await video.play();
      const detector = new detectorApi({ formats: ["ean_13", "ean_8", "code_128", "qr_code"] });
      const codes = await detector.detect(video);
      stream.getTracks().forEach((track) => track.stop());
      setBarcode(codes[0]?.rawValue || "No code detected");
    } catch {
      setBarcode("Camera scan unavailable");
    }
  };

  if (!token) {
    return (
      <main className="login-page">
        <section className="login-brand">
          <div className="brand-mark" aria-label="Medical cross">✚</div>
          <p className="eyebrow">SKEMTRON TECHNOLOGIES</p>
          <h1>SKEMTRON</h1>
        </section>
        <form className="login-card" onSubmit={registerMode ? doRegister : doLogin}>
          <p className="eyebrow dark">{registerMode ? "Create administrator" : "Secure access"}</p>
          <h2>{registerMode ? "Register" : "Sign in"}</h2>
          {registerMode ? (
            <>
              <label>Display name<input value={registration.display_name} onChange={(e) => setRegistration({ ...registration, display_name: e.target.value })} required /></label>
              <label>Username<input value={registration.username} onChange={(e) => setRegistration({ ...registration, username: e.target.value })} required /></label>
              <label>Password<input type="password" value={registration.password} onChange={(e) => setRegistration({ ...registration, password: e.target.value })} minLength={12} required /></label>
              <button type="submit">Create account</button>
            </>
          ) : (
            <>
              <label>Username<input value={login.username} onChange={(e) => setLogin({ ...login, username: e.target.value })} required /></label>
              <label>Password<input type="password" value={login.password} onChange={(e) => setLogin({ ...login, password: e.target.value })} required /></label>
              <button type="submit">Sign in</button>
            </>
          )}
          <button type="button" className="secondary-button" onClick={() => { setRegisterMode(!registerMode); setMessage(""); }}>
            {registerMode ? "Back to sign in" : "Register new account"}
          </button>
          {message && <p className="form-message">{message}</p>}
        </form>
      </main>
    );
  }

  const modules: ModuleName[] = ["Dashboard", "Patients", "Suppliers", "Purchase Orders", "Medicines", "Clinical Treatment Reference", "Procurement", "POS", "Accounting", "Reconciliation", "Reports", "SMS", "Sync", "Backup", "OCR"];
  const outstandingSupplierPayments = supplierPayments.filter((payment) => payment.outstanding_minor > 0);
  const supplierPaymentRows = supplierPayments
    .filter((payment) => !selectedSupplierId || payment.supplier_id === selectedSupplierId)
    .filter((payment) => !showOutstandingOnly || payment.outstanding_minor > 0);
  const selectedSupplier =
    supplierResults.find((supplier) => supplier.id === selectedSupplierId) ??
    suppliers.find((supplier) => supplier.id === selectedSupplierId);
  const monthlySales = dashboardAnalytics?.monthly_sales ?? [];
  const analyticsTotals = dashboardAnalytics?.totals_by_method ?? {
    cash_minor: 0,
    atm_minor: 0,
    credit_minor: 0,
    total_minor: 0,
  };
  const maximumMonthlySales = Math.max(1, ...monthlySales.map((row) => row.total_minor));
  const cashPercent = analyticsTotals.total_minor
    ? (analyticsTotals.cash_minor / analyticsTotals.total_minor) * 100
    : 0;
  const atmPercent = analyticsTotals.total_minor
    ? (analyticsTotals.atm_minor / analyticsTotals.total_minor) * 100
    : 0;
  const salesPieBackground = analyticsTotals.total_minor
    ? `conic-gradient(#26a69a 0 ${cashPercent}%, #4d96ff ${cashPercent}% ${cashPercent + atmPercent}%, #ff9f43 ${cashPercent + atmPercent}% 100%)`
    : "#e4ece8";
  const openingCashMinor = Math.round(Number(reconciliationForm.opening_cash || 0) * 100);
  const countedCashMinor = Math.round(Number(reconciliationForm.counted_cash || 0) * 100);
  const expenseMinor = Math.round(Number(reconciliationForm.expense || 0) * 100);
  const expectedCashMinor = openingCashMinor + reconciliationSales.cash_minor - expenseMinor;
  const cashVarianceMinor = countedCashMinor - expectedCashMinor;

  return (
    <main className="app">
      <aside>
        <div className="side-brand"><div className="brand-mark small" aria-label="Medical cross">✚</div><div><strong>SKEMTRON</strong><small>Health & Pharmacy</small></div></div>
        <nav>{modules.map((item) => {
          const icons: Record<ModuleName, string> = {
            Dashboard: "◆",
            Patients: "♙",
            Suppliers: "▦",
            "Purchase Orders": "▤",
            Medicines: "✚",
            Procurement: "▣",
            POS: "＋",
            Accounting: "Σ",
            Reconciliation: "≋",
            Reports: "▤",
            SMS: "✉",
            Sync: "↻",
            Backup: "⬇",
            OCR: "◉",
            "Clinical Treatment Reference": "Rx",
          };
          return <button key={item} className={active === item ? "active" : ""} onClick={() => setActive(item)}><span className="nav-icon" aria-hidden="true">{icons[item]}</span>{item}</button>;
        })}</nav>
        <button className="logout" onClick={() => { localStorage.removeItem("skemtron_token"); localStorage.removeItem(TOKEN_EXPIRY_KEY); setToken(""); }}>Sign out</button>
      </aside>

      <section className="content">
        <header className="topbar">
          <div><p className="eyebrow dark">{active}</p><h2>{active === "Dashboard" ? "Management overview" : active}</h2></div>
          <div className="status-row"><span className={health === "online" ? "status-dot online" : "status-dot"} />{health === "online" ? "Local online" : health === "checking" ? "Connecting…" : "Local offline"}</div>
        </header>

        {active === "Dashboard" && (
          <section>
            <div className="patient-finder dashboard-finder">
              <h3>Find patient</h3>
              <input
                type="search"
                value={patientSearch}
                onChange={(event) => findPatients(event.target.value)}
                placeholder="Search by mobile number, series code, or full name"
              />
              {patientSearch && (
                <div className="finder-results">
                  {patientSearchResults.map((patient) => (
                    <button
                      type="button"
                      key={patient.id}
                      onClick={() => setActive("Patients")}
                    >
                      <strong>{patient.full_name}</strong>
                      <span>{patient.code}</span>
                      <span>{patient.phone || "No phone"} | {patient.primary_language}</span>
                    </button>
                  ))}
                  {patientSearchResults.length === 0 && (
                    <p className="empty">No matching patient</p>
                  )}
                </div>
              )}
            </div>
            <div className="cards">
              <article><span>Patients</span><strong>{patients.length}</strong></article>
              <article><span>Suppliers</span><strong>{suppliers.length}</strong></article>
              <article><span>System</span><strong>{health ? "Online" : "Offline"}</strong></article>
              <button
                type="button"
                className="outstanding-summary"
                onClick={() => {
                  setSelectedSupplierId("");
                  setShowOutstandingOnly(true);
                  setActive("Suppliers");
                }}
              >
                <span>Supplier invoices outstanding</span>
                <strong>{formatMinor(outstandingSupplierPayments.reduce((sum, payment) => sum + payment.outstanding_minor, 0))}</strong>
                <small>{outstandingSupplierPayments.length} open payment records · View all</small>
              </button>
            </div>
            <div className="analytics-grid">
              <article className="analytics-card">
                <h3>Patient languages</h3>
                <div className="language-bars">
                  {["African", "English", "Urdu", "Bengali", "Arabic", "Hindi"].map((language) => {
                    const count = dashboardAnalytics?.patient_language_counts[language] ??
                      patients.filter((patient) => patient.primary_language === language).length;
                    return (
                      <div key={language}>
                        <span>{language}</span>
                        <div className="bar-track"><div className="bar-fill" style={{ width: `${patients.length ? (count / patients.length) * 100 : 0}%` }} /></div>
                        <strong>{count}</strong>
                      </div>
                    );
                  })}
                </div>
              </article>
              <article className="analytics-card">
                <h3>Sales by payment method · 12 months</h3>
                <div className="pie-chart" aria-label="Sales distribution" style={{ background: salesPieBackground }} />
                <div className="metric-row"><span className="metric-dot" style={{ background: "#26a69a" }} /><span>Cash</span><strong>{formatMinor(analyticsTotals.cash_minor)}</strong></div>
                <div className="metric-row"><span className="metric-dot" style={{ background: "#4d96ff" }} /><span>ATM / Mada</span><strong>{formatMinor(analyticsTotals.atm_minor)}</strong></div>
                <div className="metric-row"><span className="metric-dot" style={{ background: "#ff9f43" }} /><span>Credit</span><strong>{formatMinor(analyticsTotals.credit_minor)}</strong></div>
                <p>Total sales: <strong>{formatMinor(analyticsTotals.total_minor)}</strong></p>
              </article>
              <article className="analytics-card">
                <h3>Monthly sales · cash, ATM and credit</h3>
                <div className="monthly-chart" aria-label="Monthly sales by payment type">
                  {monthlySales.map((row) => (
                    <div className="month-column" key={row.month} title={`${row.label}: ${formatMinor(row.total_minor)}`}>
                      <div className="month-bars">
                        <span className="month-bar cash" style={{ height: `${Math.max(1, (row.cash_minor / maximumMonthlySales) * 112)}px` }} />
                        <span className="month-bar atm" style={{ height: `${Math.max(1, (row.atm_minor / maximumMonthlySales) * 112)}px` }} />
                        <span className="month-bar credit" style={{ height: `${Math.max(1, (row.credit_minor / maximumMonthlySales) * 112)}px` }} />
                      </div>
                      <small>{row.label.slice(0, 3)}</small>
                    </div>
                  ))}
                </div>
                <div className="metric-row"><span>Credit sales · 12 months</span><strong>{formatMinor(analyticsTotals.credit_minor)}</strong></div>
                <div className="metric-row"><span>ATM sales · 12 months</span><strong>{formatMinor(analyticsTotals.atm_minor)}</strong></div>
              </article>
              <article className="analytics-card">
                <h3>Monthly average & 3-month projection</h3>
                <p>12-month average: <strong>{formatMinor(dashboardAnalytics?.average_monthly_minor ?? 0)}</strong></p>
                <p className="projection-row">Conservative: <strong>{formatMinor(dashboardAnalytics?.projections.conservative_minor ?? 0)}</strong></p>
                <p className="projection-row">Expected: <strong>{formatMinor(dashboardAnalytics?.projections.expected_minor ?? 0)}</strong></p>
                <p className="projection-row">Optimistic: <strong>{formatMinor(dashboardAnalytics?.projections.optimistic_minor ?? 0)}</strong></p>
                <small>Estimates based on the latest 3 calendar months.</small>
              </article>
            </div>
          </section>
        )}

        {active === "Patients" && (
          <div className="patient-section">
            <div className="patient-left-column">
              <div className="patient-finder patient-finder-left">
                <h3><span aria-hidden="true">⌕</span> Find patient</h3>
                <input
                  type="search"
                  value={patientSearch}
                  onChange={(event) => findPatients(event.target.value)}
                  placeholder="Code, full name, or mobile number"
                />
                {patientSearch && (
                  <div className="finder-results">
                    {patientSearchResults.map((patient) => (
                      <article key={patient.id}>
                        <strong>{patient.full_name}</strong>
                        <span>Code: {patient.code}</span>
                        <span>Phone: {patient.phone || "Not provided"}</span>
                        <span>Language: {patient.primary_language}</span>
                      </article>
                    ))}
                    {patientSearchResults.length === 0 && <p className="empty">No matching patient</p>}
                  </div>
                )}
              </div>

              <form className="card-form patient-registration" onSubmit={registerPatient}>
                <h3><span aria-hidden="true">＋</span> Register patient</h3>
                <label>
                  Full name
                  <input required value={patientForm.full_name} onChange={(e) => setPatientForm({ ...patientForm, full_name: e.target.value })} />
                </label>
                <label>
                  Phone
                  <input required value={patientForm.phone} onChange={(e) => setPatientForm({ ...patientForm, phone: e.target.value })} />
                </label>
                <label>
                  Preferred language
                  <select value={patientForm.primary_language} onChange={(e) => setPatientForm({ ...patientForm, primary_language: e.target.value })}>
                    <option>African</option><option>English</option><option>Urdu</option><option>Bengali</option><option>Arabic</option><option>Hindi</option>
                  </select>
                </label>
                <label className="checkbox">
                  <input type="checkbox" checked={patientForm.marketing_consent} onChange={(e) => setPatientForm({ ...patientForm, marketing_consent: e.target.checked })} />
                  SMS consent
                </label>
                <button>Register patient</button>
              </form>
            </div>

            <div className="data-card patient-directory">
              <h3><span aria-hidden="true">♙</span> Patient directory</h3>
              <div className="patient-directory-head">
                <span>Full name</span><span>Patient code</span><span>Phone</span><span>Preferred language</span><span>SMS consent</span>
              </div>
              {patients.map((patient) => (
                <div className="patient-directory-row" key={patient.id}>
                  <strong>{patient.full_name}</strong>
                  <span>{patient.code}</span>
                  <span>{patient.phone || "-"}</span>
                  <span>{patient.primary_language}</span>
                  <span>{patient.marketing_consent ? "Yes" : "No"}</span>
                </div>
              ))}
              {patients.length === 0 && <p className="empty">No registered patients</p>}
            </div>
          </div>
        )}

        {active === "Suppliers" && (
          <div className="supplier-section">
            <div className="supplier-finder patient-finder">
              <h3>Find supplier</h3>
              <input
                type="search"
                value={supplierSearch}
                onChange={(event) => findSuppliers(event.target.value)}
                placeholder="Name, supplier code, VAT number, or phone"
              />
              {supplierSearch && (
                <div className="finder-results">
                  {supplierResults.map((supplier) => (
                    <button
                      type="button"
                      className={selectedSupplierId === supplier.id ? "supplier-search-result selected" : "supplier-search-result"}
                      aria-pressed={selectedSupplierId === supplier.id}
                      key={supplier.id}
                      onClick={() => {
                        setSelectedSupplierId(supplier.id);
                        setSupplierPaymentForm((current) => ({ ...current, supplier_id: supplier.id }));
                      }}
                    >
                      <strong>{supplier.name}</strong>
                      <span>{supplier.code} | VAT: {supplier.vat_number || "Not provided"}</span>
                      <span>Phone: {supplier.phone || "-"} | {supplier.phone_secondary || "-"}</span>
                      <span>Representative: {supplier.representative_name || "-"} | {supplier.representative_phone || "-"}</span>
                    </button>
                  ))}
                  {supplierSearchError && <p className="search-error">{supplierSearchError}</p>}
                  {!supplierSearchError && supplierResults.length === 0 && <p className="empty">No matching supplier</p>}
                </div>
              )}
              {selectedSupplier && (
                <p className="selected-supplier-note">
                  Showing payment records for <strong>{selectedSupplier.name}</strong>
                </p>
              )}
              {showOutstandingOnly && (
                <button type="button" className="secondary-button" onClick={() => setShowOutstandingOnly(false)}>
                  Clear outstanding filter
                </button>
              )}
            </div>
            <div className="module-grid supplier-content">
              <form className="card-form supplier-register-form" onSubmit={registerSupplier}>
                <h3>Register supplier</h3>
                <label>Name<input required value={supplierForm.name} onChange={(e) => setSupplierForm({ ...supplierForm, name: e.target.value })} /></label>
                <label>Phone 1<input required value={supplierForm.phone} onChange={(e) => setSupplierForm({ ...supplierForm, phone: e.target.value })} /></label>
                <label>Phone 2<input value={supplierForm.phone_secondary} onChange={(e) => setSupplierForm({ ...supplierForm, phone_secondary: e.target.value })} /></label>
                <label>VAT number<input value={supplierForm.vat_number} onChange={(e) => setSupplierForm({ ...supplierForm, vat_number: e.target.value })} /></label>
                <label>Representative name<input value={supplierForm.representative_name} onChange={(e) => setSupplierForm({ ...supplierForm, representative_name: e.target.value })} /></label>
                <label>Representative phone<input value={supplierForm.representative_phone} onChange={(e) => setSupplierForm({ ...supplierForm, representative_phone: e.target.value })} /></label>
                <button>Register</button>
              </form>
              <div className="data-card">
                <h3>Supplier directory</h3>
                {suppliers.map((supplier) => (
                  <div className="data-row supplier-directory-row" key={supplier.id}>
                    <strong>{supplier.name}</strong>
                    <span>{supplier.code}</span>
                    <span>{supplier.phone || "-"}</span>
                    <span>{supplier.phone_secondary || "-"}</span>
                    <span>VAT: {supplier.vat_number || "-"}</span>
                  </div>
                ))}
              </div>
              <form className="card-form supplier-payment-form" onSubmit={recordSupplierPayment}>
                <h3>Record supplier payment</h3>
                <label>
                  Supplier
                  <select
                    required
                    value={supplierPaymentForm.supplier_id || selectedSupplierId}
                    onChange={(event) => {
                      setSelectedSupplierId(event.target.value);
                      setSupplierPaymentForm({ ...supplierPaymentForm, supplier_id: event.target.value });
                    }}
                  >
                    <option value="">Select a supplier</option>
                    {suppliers.map((supplier) => (
                      <option key={supplier.id} value={supplier.id}>{supplier.name} ({supplier.code})</option>
                    ))}
                  </select>
                </label>
                <label>Payment invoice number<input required value={supplierPaymentForm.payment_invoice_number} onChange={(event) => setSupplierPaymentForm({ ...supplierPaymentForm, payment_invoice_number: event.target.value })} /></label>
                <label>Stock invoice number<input value={supplierPaymentForm.stock_invoice_number} onChange={(event) => setSupplierPaymentForm({ ...supplierPaymentForm, stock_invoice_number: event.target.value })} /></label>
                <label>Paid amount<input type="number" min="0" step="0.01" required value={supplierPaymentForm.amount_paid} onChange={(event) => setSupplierPaymentForm({ ...supplierPaymentForm, amount_paid: event.target.value })} /></label>
                <label>Outstanding amount<input type="number" min="0" step="0.01" required value={supplierPaymentForm.outstanding} onChange={(event) => setSupplierPaymentForm({ ...supplierPaymentForm, outstanding: event.target.value })} /></label>
                <label>Payment date<input type="date" required value={supplierPaymentForm.payment_date} onChange={(event) => setSupplierPaymentForm({ ...supplierPaymentForm, payment_date: event.target.value })} /></label>
                <button type="submit">Save payment</button>
              </form>
              <div className="data-card supplier-payment-history">
                <div className="payment-history-heading">
                  <h3>{selectedSupplier ? `${selectedSupplier.name} · payments` : "Supplier payments and balances"}</h3>
                  <button type="button" className="secondary-button" onClick={() => setShowOutstandingOnly(!showOutstandingOnly)}>
                    {showOutstandingOnly ? "Show all payments" : "Show outstanding only"}
                  </button>
                </div>
                <div className="payment-totals">
                  <span>Paid: <strong>{formatMinor(supplierPaymentRows.reduce((sum, payment) => sum + payment.amount_paid_minor, 0))}</strong></span>
                  <span>Outstanding: <strong>{formatMinor(supplierPaymentRows.reduce((sum, payment) => sum + payment.outstanding_minor, 0))}</strong></span>
                </div>
                {supplierPaymentRows.length === 0 && <p className="empty">No matching supplier payment records</p>}
                <div className="supplier-payment-list">
                  {supplierPaymentRows.map((payment) => (
                    <article className="supplier-payment-row" key={payment.id}>
                      <div><span>Supplier</span><strong>{payment.supplier_name} ({payment.supplier_code})</strong></div>
                      <div><span>Payment invoice</span><strong>{payment.payment_invoice_number}</strong></div>
                      <div><span>Stock invoice</span><strong>{payment.stock_invoice_number || "—"}</strong></div>
                      <div><span>Paid</span><strong>{formatMinor(payment.amount_paid_minor)}</strong></div>
                      <div><span>Outstanding</span><strong className={payment.outstanding_minor > 0 ? "amount-due" : ""}>{formatMinor(payment.outstanding_minor)}</strong></div>
                      <div><span>Payment date</span><strong>{new Date(`${payment.payment_date}T00:00:00`).toLocaleDateString()}</strong></div>
                      <div><span>Recorded</span><strong>{new Date(payment.created_at).toLocaleString()}</strong></div>
                    </article>
                  ))}
                </div>
              </div>
            </div>
          </div>
        )}

        {active === "Reports" && (
          <section>
            <div className="report-toolbar">
              <h3>Report library</h3>
              <p>Reports use live database records. Projection reports are clearly labeled as estimates.</p>
            </div>
            <div className="report-grid">
              {[
                ["Daily / Sales Report", "sales"],
                ["Procurement Report", "procurement"],
                ["Supplier Statements", "suppliers"],
                ["Patient Registration", "patients"],
                ["Cash Reconciliation", "cash"],
                ["General Journal", "journals"],
                ["Profit and Loss", "profit-loss"],
                ["Card / Bank Settlements", "cards"],
                ["SMS Campaigns", "sms"],
                ["Financial Projections", "projections"],
              ].map(([title, key]) => (
                <article className="report-card" key={key}>
                  <h4>{title}</h4>
                  <p>{key === "projections" ? "Conservative, expected, and optimistic estimates." : "PDF and Excel export of live SKEMTRON records."}</p>
                  <div className="report-actions">
                    <a href={`${API}/api/reports/${key}.pdf`} target="_blank" rel="noreferrer">PDF</a>
                    <a href={`${API}/api/reports/${key}.xlsx`} target="_blank" rel="noreferrer">Excel</a>
                  </div>
                </article>
              ))}
            </div>
          </section>
        )}

        {active === "OCR" && (
          <div className="module-grid">
            <div className="card-form">
              <h3>Invoice OCR</h3>
              <label>
                Select file
                <input type="file" accept="image/png,image/jpeg,image/tiff" onChange={(e) => e.target.files?.[0] && runOcr(e.target.files[0])} />
              </label>
              <button
                type="button"
                onClick={async () => {
                  try {
                    const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
                    const video = document.createElement("video");
                    video.srcObject = stream;
                    await video.play();
                    await new Promise((resolve) => setTimeout(resolve, 500));
                    const canvas = document.createElement("canvas");
                    canvas.width = video.videoWidth;
                    canvas.height = video.videoHeight;
                    canvas.getContext("2d")?.drawImage(video, 0, 0);
                    stream.getTracks().forEach((track) => track.stop());
                    canvas.toBlob((blob) => {
                      if (blob) runOcr(new File([blob], "camera-invoice.jpg", { type: "image/jpeg" }));
                    }, "image/jpeg", 0.92);
                  } catch {
                    setMessage("Camera access unavailable");
                  }
                }}
              >
                Scan File
              </button>
              <textarea readOnly value={ocrText} placeholder="Recognized invoice text appears here" />
            </div>
            <div className="card-form"><h3>Barcode</h3><button type="button" onClick={scanBarcode}>Scan camera barcode</button><strong>{barcode}</strong></div>
          </div>
        )}

        {active === "Purchase Orders" && (
          <PurchaseOrders token={token} onUnauthorized={() => expireSession()} />
        )}

        {active === "Clinical Treatment Reference" && (
          <ClinicalTreatmentReference token={token} onUnauthorized={() => expireSession()} />
        )}

        {active === "Medicines" && (
          <MedicineCatalog token={token} onUnauthorized={() => expireSession()} />
        )}

        {active === "Procurement" && (
          <form
            className="card-form wide-form"
            onSubmit={(event) => {
              event.preventDefault();
              if (!procurementForm.supplier_id) {
                setWorkflowMessage("Select a supplier");
                return;
              }
              const quantity = Number(procurementForm.quantity);
              const lineAmountMinor = Math.round(Number(procurementForm.line_amount) * 100);
              postWorkflow("/api/purchase-invoices", {
                supplier_id: procurementForm.supplier_id,
                invoice_number: procurementForm.invoice_number,
                invoice_date: procurementForm.invoice_date,
                due_date: procurementForm.due_date || null,
                currency: procurementForm.currency,
                lines: [{
                  description: procurementForm.description,
                  quantity,
                  unit_price_minor: lineAmountMinor,
                  tax_minor: 0,
                }],
              });
            }}
          >
            <h3>Post purchase invoice</h3>
            <div className="form-grid">
              <label>
                Supplier
                <select
                  required
                  value={procurementForm.supplier_id}
                  onChange={(e) => setProcurementForm({ ...procurementForm, supplier_id: e.target.value })}
                >
                  <option value="">Select supplier</option>
                  {suppliers.map((supplier) => (
                    <option key={supplier.id} value={supplier.id}>
                      {supplier.name} ({supplier.code})
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Supplier invoice number
                <input
                  required
                  value={procurementForm.invoice_number}
                  onChange={(e) => setProcurementForm({ ...procurementForm, invoice_number: e.target.value })}
                />
              </label>
              <label>
                Invoice date
                <input
                  type="date"
                  required
                  value={procurementForm.invoice_date}
                  onChange={(e) => setProcurementForm({ ...procurementForm, invoice_date: e.target.value })}
                />
              </label>
              <label>
                Due date
                <input
                  type="date"
                  value={procurementForm.due_date}
                  onChange={(e) => setProcurementForm({ ...procurementForm, due_date: e.target.value })}
                />
              </label>
              <label>
                Currency
                <select
                  value={procurementForm.currency}
                  onChange={(e) => setProcurementForm({ ...procurementForm, currency: e.target.value })}
                >
                  <option>PKR</option>
                  <option>SAR</option>
                  <option>USD</option>
                  <option>EUR</option>
                  <option>GBP</option>
                </select>
              </label>
              <label>
                Item or service description
                <input
                  required
                  value={procurementForm.description}
                  onChange={(e) => setProcurementForm({ ...procurementForm, description: e.target.value })}
                />
              </label>
              <label>
                Quantity
                <input
                  type="number"
                  min="1"
                  required
                  value={procurementForm.quantity}
                  onChange={(e) => setProcurementForm({ ...procurementForm, quantity: e.target.value })}
                />
              </label>
              <label>
                Line amount
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  required
                  value={procurementForm.line_amount}
                  onChange={(e) => setProcurementForm({ ...procurementForm, line_amount: e.target.value })}
                />
              </label>
            </div>
            <button type="submit">Post invoice</button>
            <button type="button" onClick={() => window.print()}>Print procurement record</button>
          </form>
        )}

        {active === "POS" && (
          <form
            className="card-form wide-form"
            onSubmit={(event) => {
              event.preventDefault();
              const quantity = Number(posForm.quantity);
              const lineAmountMinor = Math.round(Number(posForm.line_amount) * 100);
              const amountPaidMinor = Math.round(Number(posForm.amount_paid) * 100);
              postWorkflow("/api/sales", {
                patient_id: posForm.payment_method === "credit" && posForm.patient_id ? posForm.patient_id : null,
                receipt_number: posForm.receipt_number,
                currency: posForm.currency,
                payment_method: posForm.payment_method,
                amount_paid_minor: amountPaidMinor,
                lines: [{
                  description: posForm.description,
                  quantity,
                  unit_price_minor: lineAmountMinor,
                  tax_minor: 0,
                }],
              });
            }}
          >
            <h3>Post POS sale</h3>
            <div className="form-grid">
              <label>
                Receipt number
                <input
                  required
                  value={posForm.receipt_number}
                  onChange={(e) => setPosForm({ ...posForm, receipt_number: e.target.value })}
                />
              </label>
              <label>
                Currency
                <select
                  value={posForm.currency}
                  onChange={(e) => setPosForm({ ...posForm, currency: e.target.value })}
                >
                  <option>PKR</option>
                  <option>SAR</option>
                  <option>USD</option>
                  <option>EUR</option>
                  <option>GBP</option>
                </select>
              </label>
              <label>
                Payment method
                <select
                  value={posForm.payment_method}
                  onChange={(e) => setPosForm({ ...posForm, payment_method: e.target.value })}
                >
                  <option value="cash">Cash</option>
                  <option value="card">Card</option>
                  <option value="bank">Bank</option>
                  <option value="credit">Credit</option>
                </select>
              </label>
              {posForm.payment_method === "credit" && (
                <label>
                  Credit patient
                  <select
                    required
                    value={posForm.patient_id}
                    onChange={(e) => setPosForm({ ...posForm, patient_id: e.target.value })}
                  >
                    <option value="">Select registered patient</option>
                    {patients.map((patient) => (
                      <option key={patient.id} value={patient.id}>
                        {patient.full_name} - {patient.code} - {patient.phone || "No phone"}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              <label>
                Amount paid
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  required
                  value={posForm.amount_paid}
                  onChange={(e) => setPosForm({ ...posForm, amount_paid: e.target.value })}
                />
              </label>
              <label>
                Item or service description
                <input
                  required
                  value={posForm.description}
                  onChange={(e) => setPosForm({ ...posForm, description: e.target.value })}
                />
              </label>
              <label>
                Quantity
                <input
                  type="number"
                  min="1"
                  required
                  value={posForm.quantity}
                  onChange={(e) => setPosForm({ ...posForm, quantity: e.target.value })}
                />
              </label>
              <label>
                Sale line total
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  required
                  value={posForm.line_amount}
                  onChange={(e) => setPosForm({ ...posForm, line_amount: e.target.value })}
                />
              </label>
            </div>
            <button type="submit">Post sale</button>
            <button type="button" onClick={() => window.print()}>Print sale / credit record</button>
          </form>
        )}

        {active === "Accounting" && (
          <form
            className="card-form wide-form"
            onSubmit={(event) => {
              event.preventDefault();
              if (!journalForm.debit_account_id || !journalForm.credit_account_id) {
                setWorkflowMessage("Select both debit and credit accounts");
                return;
              }
              if (journalForm.debit_account_id === journalForm.credit_account_id) {
                setWorkflowMessage("Debit and credit accounts must be different");
                return;
              }
              const amountMinor = Math.round(Number(journalForm.amount) * 100);
              if (amountMinor <= 0) {
                setWorkflowMessage("Enter an amount greater than zero");
                return;
              }
              postWorkflow("/api/journal-entries", {
                entry_number: journalForm.entry_number,
                description: journalForm.description,
                entry_date: journalForm.entry_date,
                lines: [{
                  account_id: journalForm.debit_account_id,
                  debit_minor: amountMinor,
                  credit_minor: 0,
                }, {
                  account_id: journalForm.credit_account_id,
                  debit_minor: 0,
                  credit_minor: amountMinor,
                }],
              });
            }}
          >
            <h3>Post balanced journal</h3>
            <div className="form-grid">
              <label>
                Entry number
                <input
                  required
                  value={journalForm.entry_number}
                  onChange={(e) => setJournalForm({ ...journalForm, entry_number: e.target.value })}
                />
              </label>
              <label>
                Entry date
                <input
                  type="date"
                  required
                  value={journalForm.entry_date}
                  onChange={(e) => setJournalForm({ ...journalForm, entry_date: e.target.value })}
                />
              </label>
              <label>
                Description
                <input
                  required
                  value={journalForm.description}
                  onChange={(e) => setJournalForm({ ...journalForm, description: e.target.value })}
                />
              </label>
              <label>
                Debit account
                <select
                  required
                  value={journalForm.debit_account_id}
                  onChange={(e) => setJournalForm({ ...journalForm, debit_account_id: e.target.value })}
                >
                  <option value="">Select debit account</option>
                  {accounts.map((account) => (
                    <option key={account.id} value={account.id}>
                      {account.code} - {account.name} ({account.account_type})
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Credit account
                <select
                  required
                  value={journalForm.credit_account_id}
                  onChange={(e) => setJournalForm({ ...journalForm, credit_account_id: e.target.value })}
                >
                  <option value="">Select credit account</option>
                  {accounts.map((account) => (
                    <option key={account.id} value={account.id}>
                      {account.code} - {account.name} ({account.account_type})
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Amount
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  required
                  value={journalForm.amount}
                  onChange={(e) => setJournalForm({ ...journalForm, amount: e.target.value })}
                />
              </label>
            </div>
            <button type="submit">Post journal</button>
          </form>
        )}

        {active === "Reconciliation" && (
          <>
            <section className="data-card">
              <h3>Sales for {reconciliationForm.session_date}</h3>
              <div className="cards reconciliation-totals">
                <article><span>Cash sale</span><strong>{formatMinor(reconciliationSales.cash_minor)}</strong></article>
                <article><span>ATM sale</span><strong>{formatMinor(reconciliationSales.atm_minor)}</strong></article>
                <article><span>Credit sale</span><strong>{formatMinor(reconciliationSales.credit_minor)}</strong></article>
                <article><span>Total sale</span><strong>{formatMinor(reconciliationSales.total_sale_minor)}</strong></article>
              </div>
            </section>
            <form
              className="card-form wide-form"
              onSubmit={async (event) => {
                event.preventDefault();
                const saved = await postWorkflow("/api/cash-close", {
                  session_date: reconciliationForm.session_date,
                  opening_cash_minor: openingCashMinor,
                  counted_cash_minor: countedCashMinor,
                  expense_minor: expenseMinor,
                  expense_description: reconciliationForm.expense_description || null,
                });
                if (saved) await loadCashSessions();
              }}
            >
              <h3>Close cash session</h3>
              <div className="form-grid">
                <label>
                  Session date
                  <input
                    type="date"
                    required
                    value={reconciliationForm.session_date}
                    onChange={(e) => setReconciliationForm({ ...reconciliationForm, session_date: e.target.value })}
                  />
                </label>
                <label>
                  Opening cash
                  <input
                    type="number"
                    min="0"
                    step="0.01"
                    required
                    value={reconciliationForm.opening_cash}
                    onChange={(e) => setReconciliationForm({ ...reconciliationForm, opening_cash: e.target.value })}
                  />
                </label>
                <label>
                  Counted cash
                  <input
                    type="number"
                    min="0"
                    step="0.01"
                    required
                    value={reconciliationForm.counted_cash}
                    onChange={(e) => setReconciliationForm({ ...reconciliationForm, counted_cash: e.target.value })}
                  />
                </label>
                <label>
                  Expense
                  <input
                    type="number"
                    min="0"
                    step="0.01"
                    value={reconciliationForm.expense}
                    onChange={(e) => setReconciliationForm({ ...reconciliationForm, expense: e.target.value })}
                  />
                </label>
                <label className="expense-description">
                  Expense description
                  <input
                    value={reconciliationForm.expense_description}
                    onChange={(e) => setReconciliationForm({ ...reconciliationForm, expense_description: e.target.value })}
                    placeholder="Short description"
                  />
                </label>
              </div>
              <div className="reconciliation-balance">
                <p>Expected cash: <strong>{formatMinor(expectedCashMinor)}</strong></p>
                <p>Cash balance: <strong>{formatMinor(countedCashMinor)}</strong></p>
                <p>Cash variance: <strong>{formatMinor(cashVarianceMinor)}</strong></p>
                <p>ATM balance: <strong>{formatMinor(reconciliationSales.atm_minor)}</strong></p>
              </div>
              <button type="submit">Close session</button>
            </form>
            <section className="data-card cash-session-history">
              <h3>Reconciliation history</h3>
              {cashSessions.length === 0 ? (
                <p className="empty">No cash sessions have been closed.</p>
              ) : (
                <div className="supplier-payment-list">
                  {cashSessions.map((session) => (
                    <article className="supplier-payment-row" key={session.id}>
                      <div><span>Date</span><strong>{session.session_date}</strong></div>
                      <div><span>Total sale</span><strong>{formatMinor(session.total_sale_minor)}</strong></div>
                      <div><span>Cash balance</span><strong>{formatMinor(session.counted_cash_minor)}</strong></div>
                      <div><span>Variance</span><strong>{formatMinor(session.variance_minor)}</strong></div>
                      <div><span>Expense</span><strong>{formatMinor(session.expense_minor)}</strong></div>
                      <div><span>ATM balance</span><strong>{formatMinor(session.atm_balance_minor)}</strong></div>
                      <div><span>Status</span><strong>{session.status}</strong></div>
                      {session.expense_description && (
                        <div><span>Expense details</span><strong>{session.expense_description}</strong></div>
                      )}
                    </article>
                  ))}
                </div>
              )}
            </section>
          </>
        )}

        {active === "SMS" && (
          <form
            className="card-form wide-form"
            onSubmit={async (event) => {
              event.preventDefault();
              const templates = {
                African: smsForm.African,
                English: smsForm.English,
                Urdu: smsForm.Urdu,
                Bengali: smsForm.Bengali,
                Arabic: smsForm.Arabic,
                Hindi: smsForm.Hindi,
              };
              const campaignResponse = await fetch(`${API}/api/sms-campaigns`, {
                method: "POST",
                headers: authHeaders(),
                body: JSON.stringify({
                  name: smsForm.name,
                  pharmacy_name: smsForm.pharmacy_name,
                  templates,
                }),
              });
              if (!campaignResponse.ok) {
                setWorkflowMessage("Unable to create campaign");
                return;
              }
              const campaign = await campaignResponse.json();
              const prepareResponse = await fetch(
                `${API}/api/sms-campaigns/${campaign.id}/prepare`,
                { method: "POST", headers: authHeaders() },
              );
              if (!prepareResponse.ok) {
                setWorkflowMessage("Unable to prepare campaign");
                return;
              }
              const previewResponse = await fetch(
                `${API}/api/sms-campaigns/${campaign.id}/preview`,
                { headers: authHeaders() },
              );
              if (previewResponse.ok) {
                setSmsPreview(await previewResponse.json());
              }
              setWorkflowMessage("Campaign prepared and recipient preview updated");
            }}
          >
            <h3>Create and preview promotion</h3>
            <label>
              Campaign name
              <input
                required
                value={smsForm.name}
                onChange={(e) => setSmsForm({ ...smsForm, name: e.target.value })}
              />
            </label>
            <label>
              Pharmacy name
              <input
                required
                value={smsForm.pharmacy_name}
                onChange={(e) => setSmsForm({ ...smsForm, pharmacy_name: e.target.value })}
                placeholder="Sama Al Dawa Pharmacy, Mushrifa Jeddah"
              />
            </label>
            <section className="sms-preview">
              <h4>Automatic language routing</h4>
              <p>
                Each registered patient receives only the approved message matching their saved primary language.
                African, English, Urdu, Bengali, Arabic, and Hindi are selected automatically; no language choice is required.
              </p>
              <div className="preview-list">
                {(["African", "English", "Urdu", "Bengali", "Arabic", "Hindi"] as const).map((language) => (
                  <article key={language}>
                    <strong>{language}</strong>
                    <p>{smsForm[language].replace("{pharmacy}", smsForm.pharmacy_name)}</p>
                  </article>
                ))}
              </div>
            </section>
            <button type="submit">Prepare consented recipients</button>

            {smsPreview && (
              <section className="sms-preview">
                <h4>Campaign preview</h4>
                <p><strong>Pharmacy:</strong> {smsPreview.pharmacy_name}</p>
                <p>
                  <strong>{smsPreview.recipient_count}</strong> eligible recipients | Estimated cost:
                  {" "} <strong>{(smsPreview.estimated_cost_minor / 100).toFixed(2)} units</strong>
                </p>
                <p>
                  Languages:{" "}
                  {Object.entries(smsPreview.language_counts)
                    .map(([language, count]) => `${language}: ${count}`)
                    .join(" | ") || "No eligible recipients"}
                </p>
                <div className="preview-list">
                  {smsPreview.previews.slice(0, 10).map((preview) => (
                    <article key={`${preview.patient_name}-${preview.language}`}>
                      <strong>{preview.patient_name}</strong>
                      <span>{preview.language}</span>
                      <p>{preview.message}</p>
                    </article>
                  ))}
                </div>
                <div className="report-actions">
                  <button
                    type="button"
                    onClick={async () => {
                      const response = await fetch(
                        `${API}/api/sms-campaigns/${smsPreview.campaign_id}/send`,
                        { method: "POST", headers: authHeaders() },
                      );
                      const result = await response.json();
                      setWorkflowMessage(
                        response.ok
                          ? `Campaign sent: ${result.sent} sent, ${result.failed} failed`
                          : result.detail || "Unable to send campaign",
                      );
                    }}
                  >
                    Send campaign
                  </button>
                  <button
                    type="button"
                    onClick={async () => {
                      const response = await fetch(
                        `${API}/api/sms-campaigns/${smsPreview.campaign_id}/report`,
                        { headers: authHeaders() },
                      );
                      if (response.ok) setSmsReport(await response.json());
                    }}
                  >
                    View delivery report
                  </button>
                </div>
              </section>
            )}
            {smsReport && (
              <section className="sms-preview">
                <h4>Delivery report</h4>
                <p>
                  Status: <strong>{smsReport.status}</strong>
                  {Object.entries(smsReport.statuses).length > 0 &&
                    ` | ${Object.entries(smsReport.statuses).map(([status, count]) => `${status}: ${count}`).join(" | ")}`}
                </p>
                <div className="preview-list">
                  {smsReport.messages.slice(0, 20).map((message) => (
                    <article key={`${message.patient_name}-${message.language}`}>
                      <strong>{message.patient_name || "Unknown patient"}</strong>
                      <span>{message.language} | {message.status}</span>
                      {message.error && <p>{message.error}</p>}
                    </article>
                  ))}
                </div>
              </section>
            )}
          </form>
        )}

        {active === "Sync" && (
          <section className="sync-workspace">
            <div className="sync-status-grid">
              <article>
                <span>Connection</span>
                <strong>
                  {!syncStatus
                    ? "Checking"
                    : !syncStatus.configured
                      ? "Not configured"
                      : syncStatus.online
                        ? "Cloud reachable"
                        : "Not verified"}
                </strong>
              </article>
              <article>
                <span>Queue</span>
                <strong>{syncStatus?.total ?? 0}</strong>
              </article>
              <article>
                <span>Applied</span>
                <strong>{syncStatus?.counts?.applied ?? 0}</strong>
              </article>
              <article>
                <span>Conflicts</span>
                <strong>{syncStatus?.counts?.conflict ?? 0}</strong>
              </article>
            </div>

            <div className="sync-actions-card card-form">
              <div>
                <h3>Auto-sync All</h3>
                <p>Send every pending, failed, or conflicted operation to the configured cloud destination.</p>
              </div>
              <button
                type="button"
                onClick={async () => {
                  const response = await fetch(`${API}/api/sync/auto-sync-all`, {
                    method: "POST",
                    headers: authHeaders(),
                  });
                  const result = await response.json();
                  setWorkflowMessage(
                    response.ok
                      ? `Sync complete: ${result.sent} sent, ${result.failed} failed`
                      : result.detail || result.message || "Auto-sync could not start",
                  );
                  await loadSync();
                }}
              >
                Auto-sync All
              </button>
            </div>

            <form
              className="card-form sync-scheduler"
              onSubmit={async (event) => {
                event.preventDefault();
                const params = new URLSearchParams({
                  enabled: String(syncSchedule.enabled),
                  scheduled_time: syncSchedule.scheduled_time,
                  timezone_name: syncSchedule.timezone_name,
                });
                const response = await fetch(`${API}/api/sync/schedule?${params}`, {
                  method: "PUT",
                  headers: authHeaders(),
                });
                if (response.ok) {
                  setSyncSchedule(await response.json());
                  setWorkflowMessage("Automatic synchronization schedule saved");
                } else {
                  const result = await response.json();
                  setWorkflowMessage(result.detail || "Unable to save schedule");
                }
              }}
            >
              <div>
                <h3>Daily synchronization scheduler</h3>
                <p>
                  Last run: {syncSchedule.last_run_at ? new Date(syncSchedule.last_run_at).toLocaleString() : "Never"}
                  {syncSchedule.last_run_status ? ` (${syncSchedule.last_run_status})` : ""}
                </p>
              </div>
              <label className="checkbox">
                <input
                  type="checkbox"
                  checked={syncSchedule.enabled}
                  onChange={(e) => setSyncSchedule({ ...syncSchedule, enabled: e.target.checked })}
                />
                Enable daily auto-sync
              </label>
              <label>
                Scheduled time
                <input
                  type="time"
                  required
                  value={syncSchedule.scheduled_time}
                  onChange={(e) => setSyncSchedule({ ...syncSchedule, scheduled_time: e.target.value })}
                />
              </label>
              <label>
                Time zone
                <select
                  value={syncSchedule.timezone_name}
                  onChange={(e) => setSyncSchedule({ ...syncSchedule, timezone_name: e.target.value })}
                >
                  <option value="Asia/Riyadh">Saudi Arabia - Asia/Riyadh</option>
                  <option value="UTC">UTC</option>
                  <option value="Asia/Dubai">Gulf - Asia/Dubai</option>
                  <option value="Asia/Karachi">Pakistan - Asia/Karachi</option>
                  <option value="Asia/Dhaka">Bangladesh - Asia/Dhaka</option>
                </select>
              </label>
              <button type="submit">Save scheduler</button>
            </form>

            <div className="sync-layout">
              <form
                className="card-form"
                onSubmit={async (event) => {
                  event.preventDefault();
                  const response = await fetch(`${API}/api/sync/operations`, {
                    method: "POST",
                    headers: authHeaders(),
                    body: JSON.stringify({
                      idempotency_key: crypto.randomUUID(),
                      entity_type: syncEntityType,
                      entity_id: crypto.randomUUID(),
                      operation: syncOperation,
                      payload: {
                        queued_at: new Date().toISOString(),
                        source: "desktop",
                      },
                    }),
                  });
                  if (response.ok) {
                    setWorkflowMessage("Operation queued and applied");
                    await loadSync();
                  } else {
                    const result = await response.json();
                    setWorkflowMessage(result.detail || "Unable to queue operation");
                  }
                }}
              >
                <h3>Queue synchronization</h3>
                <label>
                  Entity type
                  <select value={syncEntityType} onChange={(e) => setSyncEntityType(e.target.value)}>
                    <option value="sale">Sale</option>
                    <option value="purchase">Purchase invoice</option>
                    <option value="patient">Patient</option>
                    <option value="supplier">Supplier</option>
                    <option value="journal">Journal entry</option>
                    <option value="cash-close">Cash reconciliation</option>
                  </select>
                </label>
                <label>
                  Operation
                  <select value={syncOperation} onChange={(e) => setSyncOperation(e.target.value)}>
                    <option value="create">Create</option>
                    <option value="update">Update</option>
                    <option value="post">Post</option>
                    <option value="reverse">Reverse</option>
                    <option value="delete">Delete</option>
                  </select>
                </label>
                <button type="submit">Queue operation</button>
                <button type="button" className="secondary-button" onClick={loadSync}>Refresh status</button>
              </form>

              <div className="data-card sync-queue">
                <div className="sync-table-heading">
                  <h3>Synchronization queue</h3>
                  <span className={syncStatus?.health === "healthy" ? "health healthy" : "health attention"}>
                    {syncStatus?.health === "healthy" ? "Healthy" : "Needs attention"}
                  </span>
                </div>
                {syncOperations.length === 0 && <p className="empty">No synchronization operations</p>}
                {syncOperations.map((operation) => (
                  <article className="sync-row" key={operation.id}>
                    <div>
                      <strong>{operation.entity_type} / {operation.operation}</strong>
                      <span>{operation.idempotency_key}</span>
                    </div>
                    <span className={`sync-state ${operation.status}`}>{operation.status}</span>
                    <div className="sync-row-actions">
                      {operation.status !== "applied" && (
                        <button
                          type="button"
                          onClick={async () => {
                            const response = await fetch(`${API}/api/sync/operations/${operation.id}/retry`, {
                              method: "POST",
                              headers: authHeaders(),
                            });
                            if (response.ok) {
                              setWorkflowMessage("Operation retried successfully");
                              await loadSync();
                            }
                          }}
                        >
                          Retry
                        </button>
                      )}
                    </div>
                    {operation.last_error && <p className="sync-error">{operation.last_error}</p>}
                  </article>
                ))}
              </div>
            </div>
          </section>
        )}

        {active === "Backup" && (
          <section className="backup-workspace">
            <div className="backup-grid">
              <form
                className="card-form"
                onSubmit={async (event) => {
                  event.preventDefault();
                  if (backupPassphrase.length < 12) {
                    setWorkflowMessage("Use a backup passphrase with at least 12 characters");
                    return;
                  }
                  const response = await fetch(
                    `${API}/api/backups/encrypted?passphrase=${encodeURIComponent(backupPassphrase)}&name_suffix=${encodeURIComponent(backupNameSuffix)}`,
                    {
                      method: "POST",
                      headers: authHeaders(),
                    },
                  );
                  const result = await response.json();
                  if (!response.ok) {
                    setWorkflowMessage(result.detail || "Backup failed");
                    return;
                  }
                  setLastBackup({
                    filename: result.filename,
                    size_bytes: result.size_bytes,
                  });
                  setBackupPassphrase("");
                  setBackupNameSuffix("");
                  setWorkflowMessage("Encrypted backup created successfully");
                  await loadBackups();
                }}
              >
                <h3>Create encrypted backup</h3>
                <p>Creates an AES-encrypted snapshot of the local database.</p>
                <label>
                  Backup name
                  <div className="backup-name-field">
                    <span>{todayOrdinalLabel()}</span>
                    <input
                      value={backupNameSuffix}
                      onChange={(e) => setBackupNameSuffix(e.target.value)}
                      placeholder="optional title"
                      maxLength={80}
                    />
                  </div>
                </label>
                <label>
                  Backup passphrase
                  <input
                    type="password"
                    minLength={12}
                    required
                    value={backupPassphrase}
                    onChange={(e) => setBackupPassphrase(e.target.value)}
                    placeholder="Minimum 12 characters"
                  />
                </label>
                <button type="submit">Create Backup</button>
              </form>

              {lastBackup && (
                <article className="backup-result card-form">
                  <h3>Backup created</h3>
                  <strong>{lastBackup.filename}</strong>
                  <span>{(lastBackup.size_bytes / 1024).toFixed(1)} KB</span>
                  <button type="button" onClick={() => downloadBackup(lastBackup.filename)}>
                    Download backup
                  </button>
                </article>
              )}
            </div>

            <div className="data-card backup-list">
              <div className="sync-table-heading">
                <h3>Available encrypted backups</h3>
                <button type="button" onClick={loadBackups}>Refresh</button>
              </div>
              {backups.length === 0 && <p className="empty">No backups created yet</p>}
              {backups.map((backup) => (
                <article className="backup-row" key={backup.filename}>
                  <div>
                    <strong>{backup.filename}</strong>
                    <span>{new Date(backup.created_at).toLocaleString()}</span>
                  </div>
                  <span>{(backup.size_bytes / 1024).toFixed(1)} KB</span>
                  <button type="button" onClick={() => downloadBackup(backup.filename)}>
                    Download
                  </button>
                </article>
              ))}
            </div>
          </section>
        )}

        {message && <p className="toast">{message}</p>}
        {workflowMessage && <p className="toast">{workflowMessage}</p>}
      </section>
    </main>
  );
}
