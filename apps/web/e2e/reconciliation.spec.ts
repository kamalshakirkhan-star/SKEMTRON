import { expect, test } from "@playwright/test";

test("monthly reconciliation autosaves entries and recalculates monthly balances", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("skemtron_token", "reconciliation-test-token"));
  const now = new Date();
  const month = now.getMonth() + 1;
  const year = now.getFullYear();
  const monthDays = new Date(year, month, 0).getDate();
  let sheet: {
    id: string;
    year: number;
    month: number;
    month_days: number;
    entries: Array<{
      day: number;
      total_sale_minor: number;
      atm_sale_minor: number;
      expense_minor: number;
      daily_balance_minor: number;
      cumulative_balance_minor: number;
    }>;
    total_monthly_sales_minor: number;
    total_monthly_atm_sales_minor: number;
    total_monthly_expenses_minor: number;
    total_daily_balances_minor: number;
    final_cumulative_balance_minor: number;
    created_at: string;
    updated_at: string;
  } | null = null;
  const savedEntries = new Map<number, { total_sale_minor: number; atm_sale_minor: number; expense_minor: number }>();
  const upsertedDays: number[] = [];

  const buildSheet = () => {
    let cumulative = 0;
    let totalSales = 0;
    let totalAtm = 0;
    let totalExpenses = 0;
    let totalDailyBalances = 0;
    const entries = [];
    for (let day = 1; day <= monthDays; day += 1) {
      const saved = savedEntries.get(day);
      if (!saved) continue;
      const daily = saved.total_sale_minor - saved.atm_sale_minor - saved.expense_minor;
      cumulative += daily;
      totalSales += saved.total_sale_minor;
      totalAtm += saved.atm_sale_minor;
      totalExpenses += saved.expense_minor;
      totalDailyBalances += daily;
      entries.push({
        day,
        ...saved,
        daily_balance_minor: daily,
        cumulative_balance_minor: cumulative,
      });
    }
    return {
      id: "monthly-reconciliation-1",
      year,
      month,
      month_days: monthDays,
      entries,
      total_monthly_sales_minor: totalSales,
      total_monthly_atm_sales_minor: totalAtm,
      total_monthly_expenses_minor: totalExpenses,
      total_daily_balances_minor: totalDailyBalances,
      final_cumulative_balance_minor: cumulative,
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    };
  };

  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    if (path === "/api/auth/me") {
      return route.fulfill({ json: { username: "test-user" } });
    }
    if (path === "/api/health") return route.fulfill({ json: { status: "ok" } });
    if (path === "/api/reconciliation/monthly" && request.method() === "GET") {
      return route.fulfill({ json: sheet ? [{ id: sheet.id, year, month, entry_count: savedEntries.size }] : [] });
    }
    if (path === `/api/reconciliation/monthly/${year}/${month}` && request.method() === "GET") {
      if (!sheet) {
        return route.fulfill({
          status: 404,
          contentType: "application/json",
          body: JSON.stringify({ detail: "Monthly reconciliation sheet not found" }),
        });
      }
      return route.fulfill({ json: sheet });
    }
    if (path === "/api/reconciliation/monthly" && request.method() === "POST") {
      sheet = buildSheet();
      return route.fulfill({ status: 201, json: sheet });
    }
    const entryMatch = path.match(/\/api\/reconciliation\/monthly\/\d+\/\d+\/entries\/(\d+)$/);
    if (entryMatch && request.method() === "PUT") {
      const day = Number(entryMatch[1]);
      const body = request.postDataJSON() as {
        total_sale_minor: number;
        atm_sale_minor: number;
        expense_minor: number;
      };
      savedEntries.set(day, body);
      upsertedDays.push(day);
      sheet = buildSheet();
      return route.fulfill({ json: sheet });
    }
    if (path.endsWith("/supplier-payments")) {
      return route.fulfill({ json: { totals: { paid_minor: 0, outstanding_minor: 0 }, suppliers: [] } });
    }
    if (path.endsWith("/analytics/dashboard")) {
      return route.fulfill({
        json: {
          patient_language_counts: {},
          monthly_sales: [],
          totals_by_method: { cash_minor: 0, atm_minor: 0, credit_minor: 0, total_minor: 0 },
          average_monthly_minor: 0,
          projections: { basis_months: 3, conservative_minor: 0, expected_minor: 0, optimistic_minor: 0 },
        },
      });
    }
    if (path.endsWith("/cash-close/summary")) {
      return route.fulfill({ json: { cash_minor: 0, atm_minor: 0, credit_minor: 0, total_sale_minor: 0 } });
    }
    return route.fulfill({ json: [] });
  });

  await page.goto("/");
  await page.getByRole("button", { name: "Reconciliation", exact: true }).click();
  await page.getByRole("button", { name: "Create monthly sheet" }).click();

  const enterDay = async (day: number, values: [string, string, string]) => {
    await page.getByLabel(`Day ${day} total daily sale`).fill(values[0]);
    await page.getByLabel(`Day ${day} ATM daily sale`).fill(values[1]);
    await page.getByLabel(`Day ${day} daily expenses`).fill(values[2]);
    await page.getByLabel(`Day ${day} daily expenses`).press("Tab");
  };
  await enterDay(1, ["1000", "300", "100"]);
  await enterDay(2, ["1500", "500", "200"]);
  await enterDay(3, ["2000", "700", "300"]);

  const dayOne = page.locator(".monthly-reconciliation-table tbody tr").filter({
    has: page.getByRole("rowheader", { name: "1", exact: true }),
  }).first();
  const dayTwo = page.locator(".monthly-reconciliation-table tbody tr").filter({
    has: page.getByRole("rowheader", { name: "2", exact: true }),
  }).first();
  const dayThree = page.locator(".monthly-reconciliation-table tbody tr").filter({
    has: page.getByRole("rowheader", { name: "3", exact: true }),
  }).first();
  await expect(dayOne.locator("td").nth(3)).toHaveText("600.00");
  await expect(dayTwo.locator("td").nth(4)).toHaveText("1,400.00");
  await expect(dayThree.locator("td").nth(4)).toHaveText("2,400.00");
  await expect(page.locator(".monthly-summary-grid article").nth(0).locator("strong")).toHaveText("4,500.00");
  await expect(page.locator(".monthly-summary-grid article").nth(3).locator("strong")).toHaveText("2,400.00");
  await expect.poll(() => upsertedDays.length).toBe(3);

  await page.evaluate(() => {
    window.print = () => {
      document.documentElement.dataset.printRequested = "true";
    };
  });
  await page.getByLabel("Print/export scope").selectOption("range");
  await page.getByLabel("From day").fill("2");
  await page.getByLabel("To day").fill("3");
  await page.getByRole("button", { name: "Print", exact: true }).click();
  await expect(dayOne).toHaveClass(/print-hidden/);
  await expect(dayTwo).not.toHaveClass(/print-hidden/);
  expect(await page.locator("html").getAttribute("data-print-requested")).toBe("true");

  await page.getByLabel("Day 1 total daily sale").fill("abc");
  await expect(page.getByText(/Use digits and an optional decimal point/)).toBeVisible();
  expect(upsertedDays).toEqual([1, 2, 3]);
});
