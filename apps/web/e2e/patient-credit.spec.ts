import { expect, test } from "@playwright/test";

const patient = {
  id: "5ed49acd-390c-4121-a3fb-c0111df54e6e",
  code: "CR001",
  full_name: "Credit Test Patient",
  phone: "0555123456",
  total_credit_minor: 0,
  paid_minor: 0,
  outstanding_minor: 0,
};

const medicine = {
  id: "28e654c1-8c43-4dd1-ad62-7cd4a64d6c0a",
  brand_name: "Test Paracetamol",
  generic_name: "Paracetamol",
  active_ingredient: "Paracetamol",
  strength: "500 mg",
  dosage_form: "Tablet",
  pack_size: "20",
  manufacturer: null,
};

const dashboard = {
  patient_language_counts: {},
  monthly_sales: [],
  totals_by_method: {
    cash_minor: 0,
    atm_minor: 0,
    credit_minor: 0,
    total_minor: 0,
  },
  average_monthly_minor: 0,
  projections: {
    basis_months: 3,
    conservative_minor: 0,
    expected_minor: 0,
    optimistic_minor: 0,
  },
};

async function mockApplicationApi(page: import("@playwright/test").Page) {
  let createdTransaction: Record<string, unknown> | null = null;
  const creditSearches: Array<{ path: string; search: string | null }> = [];
  await page.addInitScript(() => localStorage.setItem("skemtron_token", "credit-ui-test-token"));
  await page.route("**/api/**", async (route) => {
    const url = new URL(route.request().url());
    const method = route.request().method();
    let response: unknown = [];
    if (
      method === "GET" &&
      ["/api/credit/sales", "/api/credit/ledger"].includes(url.pathname)
    ) {
      creditSearches.push({ path: url.pathname, search: url.searchParams.get("search") });
    }

    if (url.pathname === "/api/health") response = { status: "ok" };
    else if (url.pathname === "/api/auth/me") response = { username: "test-user" };
    else if (url.pathname === "/api/analytics/dashboard") response = dashboard;
    else if (url.pathname === "/api/supplier-payments") response = { suppliers: [] };
    else if (url.pathname === "/api/credit/summary") {
      response = {
        total_credit_sales_minor: createdTransaction ? 1250 : 0,
        total_payments_received_minor: 0,
        total_outstanding_minor: createdTransaction ? 1250 : 0,
        patients_with_outstanding: createdTransaction ? 1 : 0,
      };
    } else if (url.pathname === "/api/credit/patients" && method === "GET") {
      response = [patient];
    } else if (url.pathname === `/api/credit/patients/${patient.id}` && method === "GET") {
      response = {
        patient,
        total_credit_minor: 0,
        total_paid_minor: 0,
        outstanding_minor: 0,
        transactions: [],
      };
    } else if (url.pathname === "/api/credit/sales" && method === "POST") {
      createdTransaction = {
        id: "bb0393e2-63d8-4ed1-82fb-8331e8057397",
        transaction_number: "PCS-20261218-ABCDEF0123",
        patient_id: patient.id,
        patient_name: patient.full_name,
        patient_code: patient.code,
        patient_phone: patient.phone,
        sale_id: "99c9a67c-7c7c-4c3e-83cf-9111f56e1d04",
        created_at: "2026-12-18T10:00:00+00:00",
        currency: "SAR",
        total_minor: 1250,
        paid_minor: 0,
        outstanding_minor: 1250,
        status: "unpaid",
        products: [{
          id: "2a5ad9b7-5e14-4a56-a4d8-20cebc2f4d84",
          medicine_id: medicine.id,
          description: medicine.brand_name,
          quantity: 1,
          unit_price_minor: 1250,
          line_total_minor: 1250,
        }],
        payments: [],
      };
      response = createdTransaction;
    } else if (url.pathname === "/api/credit/sales") response = { total: 0, items: [] };
    else if (url.pathname === "/api/credit/ledger") response = { total: 0, items: [] };
    else if (url.pathname === "/api/medicines/count") response = { count: 15000 };
    else if (url.pathname === "/api/medicines" && url.searchParams.has("search")) response = [medicine];

    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(response),
    });
  });
  return creditSearches;
}

test("patient credit sale selects existing records, calculates and saves one transaction", async ({ page }) => {
  await mockApplicationApi(page);
  await page.goto("/");
  await page.getByRole("button", { name: "Patient Credit Management" }).click();

  await page.getByLabel("Search existing patient").fill("C");
  await page.getByRole("option", { name: /Credit Test Patient/ }).click();
  const medicineSearch = page.getByLabel("Search medicine database");
  await medicineSearch.fill("T");
  const medicineOption = page.getByRole("option", { name: /Test Paracetamol/ });
  await expect(medicineOption).toBeVisible();
  const [searchBounds, optionBounds] = await Promise.all([
    medicineSearch.boundingBox(),
    medicineOption.boundingBox(),
  ]);
  expect(searchBounds).not.toBeNull();
  expect(optionBounds).not.toBeNull();
  expect(optionBounds!.x).toBeGreaterThanOrEqual(searchBounds!.x - 1);
  expect(optionBounds!.y).toBeGreaterThan(searchBounds!.y);
  expect(optionBounds!.y + optionBounds!.height).toBeLessThan(768);
  await medicineOption.click();
  await page.getByLabel("Unit price (SAR)").fill("12.50");
  await page.getByRole("button", { name: "Add product" }).click();

  await expect(page.locator(".credit-sale-table tfoot")).toContainText("SAR 12.50");
  await page.getByRole("button", { name: "Save credit sale" }).click();
  await expect(page.getByRole("status")).toContainText("PCS-20261218-ABCDEF0123");

  await page.getByRole("button", { name: "Pay Credit" }).click();
  const paymentPatientSearch = page.getByLabel("Find patient to receive payment");
  await paymentPatientSearch.fill("C");
  await page.getByRole("option", { name: /Credit Test Patient/ }).click();
  await expect(page.locator(".credit-patient-balance")).toContainText("Credit Test Patient");
});

test("credit register and ledger search automatically after one word", async ({ page }) => {
  const creditSearches = await mockApplicationApi(page);
  await page.goto("/");
  await page.getByRole("button", { name: "Patient Credit Management" }).click();

  await page.getByRole("button", { name: "Credit Register" }).click();
  await page.getByLabel("Search").fill("PCS");
  await expect.poll(() =>
    creditSearches.some((entry) => entry.path === "/api/credit/sales" && entry.search === "PCS"),
  ).toBe(true);

  await page.getByRole("button", { name: "Credit Entries" }).click();
  await page.getByLabel("Patient / entry search").fill("receipt");
  await expect.poll(() =>
    creditSearches.some((entry) => entry.path === "/api/credit/ledger" && entry.search === "receipt"),
  ).toBe(true);
});

test("global shell fits desktop widths and medicines no longer shows the full catalog table", async ({ page }) => {
  await mockApplicationApi(page);
  await page.goto("/");
  for (const viewport of [{ width: 1366, height: 768 }, { width: 1920, height: 1080 }]) {
    await page.setViewportSize(viewport);
    await page.getByRole("button", { name: "Patient Credit Management" }).click();
    await expect(page.locator(".credit-summary-cards")).toBeVisible();
    const dimensions = await page.evaluate(() => ({
      viewportWidth: document.documentElement.clientWidth,
      documentWidth: document.documentElement.scrollWidth,
      viewportHeight: document.documentElement.clientHeight,
      documentHeight: document.documentElement.scrollHeight,
    }));
    expect(dimensions.documentWidth).toBeLessThanOrEqual(dimensions.viewportWidth);
    expect(dimensions.documentHeight).toBeLessThanOrEqual(dimensions.viewportHeight);
    if (viewport.width === 1366) {
      const creditOverflow = await page.locator(".content").evaluate(
        (element) => element.scrollHeight - element.clientHeight,
      );
      expect(creditOverflow, "credit sale should fit the first desktop viewport").toBeLessThanOrEqual(20);
    }

    await page.getByRole("button", { name: "Medicines", exact: true }).click();
    await expect(page.getByText("15,000 Medicines Available")).toBeVisible();
    await expect(page.locator(".medicine-directory table")).toHaveCount(0);
    if (viewport.width === 1366) {
      const medicineOverflow = await page.locator(".content").evaluate(
        (element) => element.scrollHeight - element.clientHeight,
      );
      expect(medicineOverflow, "medicine tools should fit the first desktop viewport").toBeLessThanOrEqual(20);
    }
  }

  await expect(page.getByRole("button", { name: "POS", exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Accounting", exact: true })).toHaveCount(0);

  const medicineDirectorySearch = page.getByLabel("Search medicines");
  await medicineDirectorySearch.fill("T");
  const directoryOption = page.getByRole("option", { name: /Test Paracetamol/ });
  await expect(directoryOption).toBeVisible();
  await directoryOption.click();
  await expect(page.locator(".medicine-selected-record")).toContainText("Test Paracetamol");
});
