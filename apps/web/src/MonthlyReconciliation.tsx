import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import API from "./api";

type ReconciliationEntry = {
  day: number;
  total_sale_minor: number;
  atm_sale_minor: number;
  expense_minor: number;
  daily_balance_minor: number;
  cumulative_balance_minor: number;
};

type ReconciliationSheet = {
  id: string;
  year: number;
  month: number;
  month_days: number;
  entries: ReconciliationEntry[];
  total_monthly_sales_minor: number;
  total_monthly_atm_sales_minor: number;
  total_monthly_expenses_minor: number;
  total_daily_balances_minor: number;
  final_cumulative_balance_minor: number;
  created_at: string;
  updated_at: string;
};

type ReconciliationHistoryItem = {
  id: string;
  year: number;
  month: number;
  entry_count: number;
  updated_at: string;
};

type EntryDraft = {
  total: string;
  atm: string;
  expense: string;
};

type DraftMap = Record<number, EntryDraft>;
type EntryMap = Record<number, ReconciliationEntry>;
type MessageMap = Record<number, string>;
type ParsedEntry = {
  total: number;
  atm: number;
  expense: number;
};

const EMPTY_DRAFT: EntryDraft = { total: "", atm: "", expense: "" };
const MAX_MINOR_UNITS = 2_147_483_647;

function authHeaders(token: string, withJson = false): HeadersInit {
  return {
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...(withJson ? { "Content-Type": "application/json" } : {}),
  };
}

function formatMinor(minor: number): string {
  return (minor / 100).toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

function minorToInput(minor: number): string {
  return (minor / 100).toFixed(2);
}

function parseMinor(value: string): number | null {
  if (!value.trim()) return 0;
  const match = /^(\d*)(?:\.(\d{0,2}))?$/.exec(value);
  if (!match || (!match[1] && !match[2])) return null;
  const whole = Number(match[1] || "0");
  const fraction = Number((match[2] || "").padEnd(2, "0"));
  const minor = whole * 100 + fraction;
  return Number.isSafeInteger(minor) && minor <= MAX_MINOR_UNITS ? minor : null;
}

function draftFromEntry(entry?: ReconciliationEntry): EntryDraft {
  return entry
    ? {
        total: minorToInput(entry.total_sale_minor),
        atm: minorToInput(entry.atm_sale_minor),
        expense: minorToInput(entry.expense_minor),
      }
    : EMPTY_DRAFT;
}

function formatDraft(draft: EntryDraft): EntryDraft {
  const formatValue = (value: string) => {
    const minor = parseMinor(value);
    return value.trim() && minor !== null ? minorToInput(minor) : value;
  };
  return {
    total: formatValue(draft.total),
    atm: formatValue(draft.atm),
    expense: formatValue(draft.expense),
  };
}

function entryMapFromSheet(sheet: ReconciliationSheet): EntryMap {
  return Object.fromEntries(sheet.entries.map((entry) => [entry.day, entry]));
}

function draftsFromSheet(sheet: ReconciliationSheet): DraftMap {
  return Object.fromEntries(
    sheet.entries.map((entry) => [entry.day, draftFromEntry(entry)]),
  );
}

function validateDraft(draft: EntryDraft): { error: string | null; parsed?: ParsedEntry } {
  const total = parseMinor(draft.total);
  const atm = parseMinor(draft.atm);
  const expense = parseMinor(draft.expense);
  if (total === null || atm === null || expense === null) {
    return { error: "Enter a non-negative amount with no more than two decimal places." };
  }
  if (atm > total) return { error: "ATM daily sale cannot exceed total daily sale." };
  if (expense > total - atm) {
    return { error: "Daily expenses cannot exceed the available cash balance." };
  }
  return { error: null, parsed: { total, atm, expense } };
}

async function ensureResponse(
  response: Response,
  onUnauthorized: () => void,
): Promise<void> {
  if (response.status === 401) {
    onUnauthorized();
    throw new Error("Your session has expired. Sign in again to continue.");
  }
  if (response.ok) return;
  const text = await response.text();
  let detail = text;
  try {
    const body = JSON.parse(text);
    detail = body.detail || text;
  } catch {
    detail = text;
  }
  throw new Error(detail || `Request failed (${response.status}).`);
}

function monthLabel(month: number, year: number): string {
  return new Intl.DateTimeFormat(undefined, { month: "long" }).format(
    new Date(year, month - 1, 1),
  );
}

function periodKey(year: number, month: number): string {
  return `${year}-${month}`;
}

type Props = {
  token: string;
  onUnauthorized: () => void;
};

export default function MonthlyReconciliation({ token, onUnauthorized }: Props) {
  const today = new Date();
  const [year, setYear] = useState(today.getFullYear());
  const [month, setMonth] = useState(today.getMonth() + 1);
  const [yearInput, setYearInput] = useState(String(today.getFullYear()));
  const [monthInput, setMonthInput] = useState(String(today.getMonth() + 1));
  const [sheet, setSheet] = useState<ReconciliationSheet | null>(null);
  const [history, setHistory] = useState<ReconciliationHistoryItem[]>([]);
  const [entries, setEntries] = useState<EntryMap>({});
  const [drafts, setDrafts] = useState<DraftMap>({});
  const [inputErrors, setInputErrors] = useState<MessageMap>({});
  const [saveErrors, setSaveErrors] = useState<MessageMap>({});
  const [pendingSaves, setPendingSaves] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [creating, setCreating] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [message, setMessage] = useState("");
  const [saveStatus, setSaveStatus] = useState("Changes save automatically.");
  const [printScope, setPrintScope] = useState("month");
  const [printDay, setPrintDay] = useState("");
  const [printFromDay, setPrintFromDay] = useState("");
  const [printToDay, setPrintToDay] = useState("");
  const [printError, setPrintError] = useState("");
  const draftsRef = useRef<DraftMap>({});
  const entriesRef = useRef<EntryMap>({});
  const selectedPeriodRef = useRef(periodKey(year, month));
  const timersRef = useRef<Map<string, number>>(new Map());
  const saveChainsRef = useRef<Map<string, Promise<void>>>(new Map());
  const pendingSavesRef = useRef(new Set<string>());
  const unauthorizedRef = useRef(onUnauthorized);
  unauthorizedRef.current = onUnauthorized;

  const dayCount = sheet?.month_days ?? new Date(year, month, 0).getDate();
  const days = useMemo(
    () => Array.from({ length: dayCount }, (_, index) => index + 1),
    [dayCount],
  );

  function installSheet(next: ReconciliationSheet) {
    const nextEntries = entryMapFromSheet(next);
    const nextDrafts = draftsFromSheet(next);
    setSheet(next);
    entriesRef.current = nextEntries;
    draftsRef.current = nextDrafts;
    setEntries(nextEntries);
    setDrafts(nextDrafts);
    setInputErrors({});
    setSaveErrors({});
    selectedPeriodRef.current = periodKey(next.year, next.month);
  }

  function markPendingSave(key: string, pending: boolean) {
    if (pending) pendingSavesRef.current.add(key);
    else pendingSavesRef.current.delete(key);
    setPendingSaves(Array.from(pendingSavesRef.current));
  }

  async function loadHistory() {
    const response = await fetch(`${API}/api/reconciliation/monthly`, {
      headers: authHeaders(token),
    });
    await ensureResponse(response, unauthorizedRef.current);
    setHistory(await response.json());
  }

  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    selectedPeriodRef.current = periodKey(year, month);
    setLoading(true);
    setMessage("");
    setSheet(null);
    entriesRef.current = {};
    draftsRef.current = {};
    setEntries({});
    setDrafts({});
    fetch(`${API}/api/reconciliation/monthly/${year}/${month}`, {
      headers: authHeaders(token),
      signal: controller.signal,
    })
      .then(async (response) => {
        if (response.status === 404) {
          if (!active) return;
          setSheet(null);
          entriesRef.current = {};
          draftsRef.current = {};
          setEntries({});
          setDrafts({});
          setInputErrors({});
          setSaveErrors({});
          return;
        }
        await ensureResponse(response, unauthorizedRef.current);
        const data = (await response.json()) as ReconciliationSheet;
        if (!Array.isArray(data.entries) || !Number.isInteger(data.month_days)) {
          throw new Error("The server returned an invalid monthly reconciliation sheet.");
        }
        if (active) installSheet(data);
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        if (active) {
          setMessage(error instanceof Error ? error.message : "Unable to load the monthly sheet.");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [year, month, token]);

  useEffect(() => {
    let active = true;
    loadHistory().catch((error: unknown) => {
      if (active) {
        setMessage(error instanceof Error ? error.message : "Unable to load saved monthly sheets.");
      }
    });
    return () => {
      active = false;
    };
  }, [token]);

  const computed = useMemo(() => {
    let running = 0;
    let cumulativeValid = true;
    let totalSales = 0;
    let totalAtm = 0;
    let totalExpenses = 0;
    let totalDailyBalances = 0;
    let allValid = true;
    const rows = days.map((day) => {
      const draft = drafts[day] ?? EMPTY_DRAFT;
      const validation = validateDraft(draft);
      const error = inputErrors[day] || saveErrors[day] || validation.error;
      if (error || !validation.parsed) {
        allValid = false;
        cumulativeValid = false;
        return { day, draft, error, daily: null as number | null, cumulative: null as number | null };
      }
      const { total, atm, expense } = validation.parsed;
      const daily = total - atm - expense;
      totalSales += total;
      totalAtm += atm;
      totalExpenses += expense;
      totalDailyBalances += daily;
      if (cumulativeValid) running += daily;
      return { day, draft, error: null, daily, cumulative: cumulativeValid ? running : null };
    });
    return {
      rows,
      allValid,
      totalSales,
      totalAtm,
      totalExpenses,
      totalDailyBalances,
      finalCumulative: running,
    };
  }, [days, drafts, inputErrors, saveErrors]);

  function scheduleSave(
    targetYear: number,
    targetMonth: number,
    day: number,
    draft: EntryDraft,
    delay: number,
  ) {
    const targetKey = periodKey(targetYear, targetMonth);
    const timerKey = `${targetKey}:${day}`;
    const previousTimer = timersRef.current.get(timerKey);
    if (previousTimer !== undefined) window.clearTimeout(previousTimer);
    if (delay === 0) {
      timersRef.current.delete(timerKey);
      void saveRow(targetYear, targetMonth, day, draft, targetKey);
      return;
    }
    const timer = window.setTimeout(() => {
      timersRef.current.delete(timerKey);
      void saveRow(targetYear, targetMonth, day, draft, targetKey);
    }, delay);
    timersRef.current.set(timerKey, timer);
  }

  function saveRow(
    targetYear: number,
    targetMonth: number,
    day: number,
    draft: EntryDraft,
    targetKey: string,
  ): Promise<void> {
    const validation = validateDraft(draft);
    if (validation.error || !validation.parsed) {
      if (selectedPeriodRef.current === targetKey) {
        setSaveErrors((current) => ({ ...current, [day]: validation.error || "Invalid entry." }));
      }
      return Promise.resolve();
    }
    const saved = selectedPeriodRef.current === targetKey ? entriesRef.current[day] : undefined;
    const hasInput = Boolean(draft.total || draft.atm || draft.expense);
    if (!saved && !hasInput) {
      markPendingSave(`${targetKey}:${day}`, false);
      return Promise.resolve();
    }
    if (
      saved &&
      saved.total_sale_minor === validation.parsed.total &&
      saved.atm_sale_minor === validation.parsed.atm &&
      saved.expense_minor === validation.parsed.expense
    ) {
      markPendingSave(`${targetKey}:${day}`, false);
      return Promise.resolve();
    }

    const chainKey = `${targetKey}:${day}`;
    const previous = saveChainsRef.current.get(chainKey) ?? Promise.resolve();
    const task = previous.then(async () => {
      if (
        selectedPeriodRef.current === targetKey &&
        JSON.stringify(draftsRef.current[day] ?? EMPTY_DRAFT) !== JSON.stringify(draft)
      ) {
        return;
      }
      if (selectedPeriodRef.current === targetKey) setSaveStatus("Saving changes...");
      const response = await fetch(
        `${API}/api/reconciliation/monthly/${targetYear}/${targetMonth}/entries/${day}`,
        {
          method: "PUT",
          headers: authHeaders(token, true),
          body: JSON.stringify({
            total_sale_minor: validation.parsed?.total,
            atm_sale_minor: validation.parsed?.atm,
            expense_minor: validation.parsed?.expense,
          }),
        },
      );
      await ensureResponse(response, unauthorizedRef.current);
      const data = (await response.json()) as ReconciliationSheet;
      if (selectedPeriodRef.current === targetKey) {
        const nextEntries = entryMapFromSheet(data);
        setSheet(data);
        entriesRef.current = nextEntries;
        setEntries(nextEntries);
        setSaveErrors((current) => {
          const next = { ...current };
          delete next[day];
          return next;
        });
        setSaveStatus("All valid changes saved.");
        if (
          JSON.stringify(draftsRef.current[day] ?? EMPTY_DRAFT) === JSON.stringify(draft)
        ) {
          markPendingSave(chainKey, false);
        }
      }
      void loadHistory().catch((error: unknown) => {
        setMessage(error instanceof Error ? error.message : "Unable to refresh monthly history.");
      });
    }).catch((error: unknown) => {
      if (selectedPeriodRef.current === targetKey) {
        const detail = error instanceof Error ? error.message : "Unable to save this daily entry.";
        setSaveErrors((current) => ({ ...current, [day]: detail }));
        setSaveStatus("Some changes could not be saved.");
      }
    });
    saveChainsRef.current.set(chainKey, task);
    return task;
  }

  function updateField(day: number, field: keyof EntryDraft, value: string) {
    const timerKey = `${periodKey(year, month)}:${day}`;
    if (!/^\d*(?:\.\d{0,2})?$/.test(value)) {
      const timer = timersRef.current.get(timerKey);
      if (timer !== undefined) window.clearTimeout(timer);
      timersRef.current.delete(timerKey);
      setInputErrors((current) => ({
        ...current,
        [day]: "Use digits and an optional decimal point with up to two decimal places.",
      }));
      return;
    }
    const currentDraft = draftsRef.current[day] ?? draftFromEntry(entriesRef.current[day]);
    const nextDraft = { ...currentDraft, [field]: value };
    const nextDrafts = { ...draftsRef.current, [day]: nextDraft };
    draftsRef.current = nextDrafts;
    setDrafts(nextDrafts);
    setInputErrors((current) => {
      const next = { ...current };
      delete next[day];
      return next;
    });
    setSaveErrors((current) => {
      const next = { ...current };
      delete next[day];
      return next;
    });
    setSaveStatus("Changes save automatically.");
    markPendingSave(timerKey, true);
    scheduleSave(year, month, day, nextDraft, 500);
  }

  function openSelectedPeriod() {
    const nextYear = Number(yearInput);
    const nextMonth = Number(monthInput);
    if (!Number.isInteger(nextYear) || nextYear < 1900 || nextYear > 2200) {
      setMessage("Enter a year between 1900 and 2200.");
      return;
    }
    if (!Number.isInteger(nextMonth) || nextMonth < 1 || nextMonth > 12) {
      setMessage("Choose a valid month.");
      return;
    }
    if (
      periodKey(nextYear, nextMonth) !== periodKey(year, month) &&
      pendingSaves.some((key) => key.startsWith(`${periodKey(year, month)}:`))
    ) {
      setMessage("Save or correct this month's pending entries before switching periods.");
      return;
    }
    setMessage("");
    setYear(nextYear);
    setMonth(nextMonth);
  }

  async function createSheet() {
    setCreating(true);
    setMessage("");
    try {
      const response = await fetch(`${API}/api/reconciliation/monthly`, {
        method: "POST",
        headers: authHeaders(token, true),
        body: JSON.stringify({ year, month }),
      });
      await ensureResponse(response, unauthorizedRef.current);
      installSheet((await response.json()) as ReconciliationSheet);
      await loadHistory();
      setSaveStatus("Monthly sheet created.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Unable to create the monthly sheet.");
    } finally {
      setCreating(false);
    }
  }

  async function deleteEntry(day: number) {
    if (!window.confirm(`Clear the saved reconciliation entry for day ${day}?`)) return;
    setMessage("");
    try {
      const timerKey = `${periodKey(year, month)}:${day}`;
      const timer = timersRef.current.get(timerKey);
      if (timer !== undefined) window.clearTimeout(timer);
      timersRef.current.delete(timerKey);
      await saveChainsRef.current.get(timerKey);
      const response = await fetch(
        `${API}/api/reconciliation/monthly/${year}/${month}/entries/${day}`,
        { method: "DELETE", headers: authHeaders(token) },
      );
      await ensureResponse(response, unauthorizedRef.current);
      const nextEntries = { ...entriesRef.current };
      delete nextEntries[day];
      entriesRef.current = nextEntries;
      setEntries(nextEntries);
      setSheet((current) => current ? { ...current, updated_at: new Date().toISOString() } : current);
      const nextDrafts = { ...draftsRef.current };
      delete nextDrafts[day];
      draftsRef.current = nextDrafts;
      setDrafts(nextDrafts);
      setInputErrors((current) => {
        const next = { ...current };
        delete next[day];
        return next;
      });
      setSaveErrors((current) => {
        const next = { ...current };
        delete next[day];
        return next;
      });
      markPendingSave(timerKey, false);
      setSaveStatus("Daily entry cleared.");
      await loadHistory();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Unable to clear this daily entry.");
    }
  }

  function selectedPrintDays(): { from: string; to: string; summaryOnly: boolean } | null {
    setPrintError("");
    if (!sheet) return null;
    if (printScope === "summary") return { from: "", to: "", summaryOnly: true };
    if (printScope === "day") {
      const day = Number(printDay);
      if (!Number.isInteger(day) || day < 1 || day > dayCount) {
        setPrintError("Choose a valid day in this month.");
        return null;
      }
      return { from: String(day), to: String(day), summaryOnly: false };
    }
    if (printScope === "range") {
      const from = Number(printFromDay);
      const to = Number(printToDay);
      if (
        !Number.isInteger(from) ||
        !Number.isInteger(to) ||
        from < 1 ||
        from > dayCount ||
        to < 1 ||
        to > dayCount ||
        from > to
      ) {
        setPrintError("Choose a valid date range within this month.");
        return null;
      }
      return { from: String(from), to: String(to), summaryOnly: false };
    }
    return { from: "", to: "", summaryOnly: false };
  }

  async function exportSheet(fileType: "xlsx" | "pdf") {
    if (!computed.allValid) {
      setPrintError("Resolve invalid or unsaved entries before exporting.");
      return;
    }
    if (pendingSaves.some((key) => key.startsWith(`${periodKey(year, month)}:`))) {
      setPrintError("Wait for this month's changes to finish saving before exporting.");
      return;
    }
    const selection = selectedPrintDays();
    if (!selection || !sheet) return;
    setExporting(true);
    setMessage("");
    try {
      const query = new URLSearchParams();
      if (selection.from) query.set("from_day", selection.from);
      if (selection.to) query.set("to_day", selection.to);
      if (selection.summaryOnly) query.set("summary_only", "true");
      const suffix = query.size ? `?${query.toString()}` : "";
      const response = await fetch(
        `${API}/api/reconciliation/monthly/${year}/${month}/export.${fileType}${suffix}`,
        { headers: authHeaders(token) },
      );
      await ensureResponse(response, unauthorizedRef.current);
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `monthly-sales-reconciliation-${year}-${String(month).padStart(2, "0")}.${fileType}`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : `Unable to export ${fileType.toUpperCase()}.`);
    } finally {
      setExporting(false);
    }
  }

  function printSheet() {
    if (!sheet) return;
    if (!computed.allValid) {
      setPrintError("Resolve invalid or unsaved entries before printing.");
      return;
    }
    if (pendingSaves.some((key) => key.startsWith(`${periodKey(year, month)}:`))) {
      setPrintError("Wait for this month's changes to finish saving before printing.");
      return;
    }
    if (!selectedPrintDays()) return;
    window.print();
  }

  function retrySave(day: number) {
    const draft = draftsRef.current[day] ?? draftFromEntry(entriesRef.current[day]);
    scheduleSave(year, month, day, draft, 0);
  }

  async function saveAllChanges() {
    if (!computed.allValid) {
      setMessage("Correct invalid daily entries before saving.");
      return;
    }
    const prefix = `${periodKey(year, month)}:`;
    const daysToSave = pendingSaves
      .filter((key) => key.startsWith(prefix))
      .map((key) => Number(key.slice(prefix.length)));
    await Promise.all(
      daysToSave.map(async (day) => {
        const key = `${prefix}${day}`;
        const timer = timersRef.current.get(key);
        if (timer !== undefined) {
          window.clearTimeout(timer);
          timersRef.current.delete(key);
          await saveRow(year, month, day, draftsRef.current[day] ?? EMPTY_DRAFT, periodKey(year, month));
          return;
        }
        await saveChainsRef.current.get(key);
      }),
    );
  }

  function selectHistory(value: string) {
    if (!value) return;
    const [historyYear, historyMonth] = value.split("-").map(Number);
    if (
      periodKey(historyYear, historyMonth) !== periodKey(year, month) &&
      pendingSaves.some((key) => key.startsWith(`${periodKey(year, month)}:`))
    ) {
      setMessage("Save or correct this month's pending entries before switching periods.");
      return;
    }
    setYearInput(String(historyYear));
    setMonthInput(String(historyMonth));
    setYear(historyYear);
    setMonth(historyMonth);
  }

  return (
    <div className={`monthly-reconciliation${printScope === "summary" ? " print-summary-only" : ""}`}>
      <header className="monthly-reconciliation-header reconciliation-no-print">
        <div>
          <h2>Monthly Sales Reconciliation</h2>
          <p>Daily cash flow is calculated and saved as you enter valid amounts.</p>
        </div>
        <div className="monthly-period-controls">
          <label>
            Month
            <select
              value={monthInput}
              onChange={(event) => setMonthInput(event.target.value)}
            >
              {Array.from({ length: 12 }, (_, index) => index + 1).map((value) => (
                <option key={value} value={value}>{monthLabel(value, year)}</option>
              ))}
            </select>
          </label>
          <label>
            Year
            <input
              type="number"
              min="1900"
              max="2200"
              step="1"
              value={yearInput}
              onChange={(event) => setYearInput(event.target.value)}
            />
          </label>
          <button type="button" className="secondary-button" onClick={openSelectedPeriod}>
            Open month
          </button>
        </div>
      </header>

      <section className="monthly-history-controls reconciliation-no-print">
        <label>
          Historical records
          <select
            value={history.some((item) => item.year === year && item.month === month) ? periodKey(year, month) : ""}
            onChange={(event) => selectHistory(event.target.value)}
          >
            <option value="">Open a saved monthly sheet</option>
            {history.map((item) => (
              <option key={item.id} value={periodKey(item.year, item.month)}>
                {monthLabel(item.month, item.year)} {item.year} ({item.entry_count} saved days)
              </option>
            ))}
          </select>
        </label>
        {sheet && <span>Last updated {new Date(sheet.updated_at).toLocaleString()}</span>}
      </section>

      {message && <p className="monthly-reconciliation-message" role="alert">{message}</p>}

      {loading ? (
        <p className="monthly-reconciliation-status">Loading monthly sheet…</p>
      ) : !sheet ? (
        <section className="monthly-empty-sheet">
          <h3>{monthLabel(month, year)} {year}</h3>
          <p>No monthly sheet exists for this period. Creating one will not change sales, inventory, or cash-session records.</p>
          <button type="button" onClick={() => void createSheet()} disabled={creating}>
            {creating ? "Creating…" : "Create monthly sheet"}
          </button>
        </section>
      ) : (
        <div className="reconciliation-print-area">
          <div className="monthly-print-heading">
            <h1>MONTHLY SALES RECONCILIATION</h1>
            <p>{monthLabel(month, year)} {year}</p>
          </div>
          <div className="monthly-sheet-toolbar reconciliation-no-print">
            <span className="monthly-save-status" role="status">{saveStatus}</span>
            <div className="monthly-export-controls">
              <button
                type="button"
                className="secondary-button"
                onClick={() => void saveAllChanges()}
                disabled={!pendingSaves.some((key) => key.startsWith(`${periodKey(year, month)}:`))}
              >
                Save changes
              </button>
              <label>
                Print/export scope
                <select value={printScope} onChange={(event) => setPrintScope(event.target.value)}>
                  <option value="month">Entire month</option>
                  <option value="day">Specific day</option>
                  <option value="range">Date range</option>
                  <option value="summary">Monthly summary only</option>
                </select>
              </label>
              {printScope === "day" && (
                <label>
                  Day
                  <input
                    type="number"
                    min="1"
                    max={dayCount}
                    value={printDay}
                    onChange={(event) => setPrintDay(event.target.value)}
                  />
                </label>
              )}
              {printScope === "range" && (
                <>
                  <label>
                    From day
                    <input
                      type="number"
                      min="1"
                      max={dayCount}
                      value={printFromDay}
                      onChange={(event) => setPrintFromDay(event.target.value)}
                    />
                  </label>
                  <label>
                    To day
                    <input
                      type="number"
                      min="1"
                      max={dayCount}
                      value={printToDay}
                      onChange={(event) => setPrintToDay(event.target.value)}
                    />
                  </label>
                </>
              )}
              <button type="button" className="secondary-button" onClick={printSheet}>
                Print
              </button>
              <button type="button" className="secondary-button" onClick={() => void exportSheet("xlsx")} disabled={exporting}>
                Export Excel
              </button>
              <button type="button" className="secondary-button" onClick={() => void exportSheet("pdf")} disabled={exporting}>
                Export PDF
              </button>
            </div>
          </div>
          {printError && <p className="monthly-reconciliation-message" role="alert">{printError}</p>}

          <section className="monthly-entry-section">
            <div className="monthly-section-heading">
              <h3>Daily entries</h3>
              <span>{monthLabel(month, year)} has {dayCount} days</span>
            </div>
            <div className="monthly-table-scroll">
              <table className="monthly-reconciliation-table">
                <thead>
                  <tr>
                    <th>Day</th>
                    <th>Total Daily Sale</th>
                    <th>ATM Daily Sale</th>
                    <th>Daily Expenses</th>
                    <th>Daily Balance</th>
                    <th>Cumulative Balance</th>
                    <th className="reconciliation-no-print">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {computed.rows.map((row) => {
                    const validation = validateDraft(row.draft);
                    const error = inputErrors[row.day] || validation.error || saveErrors[row.day];
                    const saved = entries[row.day];
                    const hideFromPrint =
                      (printScope === "day" && Number(printDay) !== row.day) ||
                      (printScope === "range" &&
                        (row.day < Number(printFromDay) || row.day > Number(printToDay)));
                    return (
                      <Fragment key={row.day}>
                        <tr
                          className={`${error ? "monthly-row-invalid" : ""}${hideFromPrint ? " print-hidden" : ""}`}
                        >
                          <th scope="row">{row.day}</th>
                          {(["total", "atm", "expense"] as const).map((field) => (
                            <td key={field}>
                              <input
                                type="text"
                                inputMode="decimal"
                                autoComplete="off"
                                aria-label={`Day ${row.day} ${field === "total" ? "total daily sale" : field === "atm" ? "ATM daily sale" : "daily expenses"}`}
                                aria-invalid={Boolean(error)}
                                value={row.draft[field]}
                                onChange={(event) => updateField(row.day, field, event.target.value)}
                                onBlur={(event) => {
                                  const rowElement = event.currentTarget.closest("tr");
                                  const nextFocus = event.relatedTarget;
                                  if (nextFocus instanceof Node && rowElement?.contains(nextFocus)) return;
                                  const timerKey = `${periodKey(year, month)}:${row.day}`;
                                  const timer = timersRef.current.get(timerKey);
                                  if (timer !== undefined) window.clearTimeout(timer);
                                  timersRef.current.delete(timerKey);
                                  const latestDraft = draftsRef.current[row.day] ?? row.draft;
                                  const formatted = formatDraft(latestDraft);
                                  if (JSON.stringify(formatted) !== JSON.stringify(latestDraft)) {
                                    const nextDrafts = { ...draftsRef.current, [row.day]: formatted };
                                    draftsRef.current = nextDrafts;
                                    setDrafts(nextDrafts);
                                  }
                                  scheduleSave(
                                    year,
                                    month,
                                    row.day,
                                    formatted,
                                    0,
                                  );
                                }}
                              />
                            </td>
                          ))}
                          <td className="monthly-calculated-value">
                            {row.daily === null ? "—" : formatMinor(row.daily)}
                          </td>
                          <td className="monthly-calculated-value">
                            {row.cumulative === null ? "—" : formatMinor(row.cumulative)}
                          </td>
                          <td className="reconciliation-no-print">
                            {saved && (
                              <button
                                type="button"
                                className="monthly-clear-button"
                                onClick={() => void deleteEntry(row.day)}
                              >
                                Clear day
                              </button>
                            )}
                          </td>
                        </tr>
                        {error && (
                          <tr className="monthly-row-error print-hidden">
                            <td colSpan={7}>
                              {error}
                              {saveErrors[row.day] && (
                                <button type="button" onClick={() => retrySave(row.day)}>
                                  Retry save
                                </button>
                              )}
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>

          <section className="monthly-summary-section">
            <h3>Monthly financial summary</h3>
            <div className="monthly-summary-grid">
              <article><span>Total Monthly Sales</span><strong>{computed.allValid ? formatMinor(computed.totalSales) : "—"}</strong></article>
              <article><span>Total Monthly ATM Sales</span><strong>{computed.allValid ? formatMinor(computed.totalAtm) : "—"}</strong></article>
              <article><span>Total Monthly Expenses</span><strong>{computed.allValid ? formatMinor(computed.totalExpenses) : "—"}</strong></article>
              <article><span>Total of Daily Balances</span><strong>{computed.allValid ? formatMinor(computed.totalDailyBalances) : "—"}</strong></article>
              <article><span>Final Monthly Cumulative Balance</span><strong>{computed.allValid ? formatMinor(computed.finalCumulative) : "—"}</strong></article>
            </div>
            {!computed.allValid && (
              <p className="monthly-summary-warning">Resolve invalid amounts before reviewing the monthly totals.</p>
            )}
          </section>

          <p className="monthly-print-timestamp">
            Printed: {new Date().toLocaleString()}
          </p>
          <div className="monthly-signatures">
            <span>Prepared by: ______________________________</span>
            <span>Verified by: ______________________________</span>
          </div>
        </div>
      )}
    </div>
  );
}
