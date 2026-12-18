import { expect, test } from "@playwright/test";

const medicines = [
  {
    id: "medicine-1",
    brand_name: "Amoxicillin Brand",
    generic_name: "Amoxicillin",
    active_ingredient: "Amoxicillin trihydrate",
    strength: "500 mg",
    dosage_form: "Capsule",
    pack_size: "20 capsules",
    manufacturer: "Health Labs",
  },
  {
    id: "medicine-2",
    brand_name: "Amoxil Brand",
    generic_name: "Amoxicillin",
    active_ingredient: "Amoxicillin trihydrate",
    strength: "250 mg",
    dosage_form: "Capsule",
    pack_size: "10 capsules",
    manufacturer: "Health Labs",
  },
];

test("purchase orders support keyboard entry, quantity editing, merging, and saved drafts", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("skemtron_token", "purchase-order-test-token"));
  let order: {
    id: string;
    order_number: string;
    status: string;
    total_packs: number;
    lines: Array<{
      id: string;
      medicine_id: string;
      brand_name: string;
      generic_name: string;
      pack_size: string;
      quantity_packs: number;
    }>;
  } | null = null;

  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    let payload: unknown = [];
    if (path === "/api/auth/me") payload = { username: "test-user" };
    if (path.endsWith("/health")) payload = { status: "ok" };
    if (path.endsWith("/supplier-payments")) {
      payload = { totals: { paid_minor: 0, outstanding_minor: 0 }, suppliers: [] };
    }
    if (path.endsWith("/analytics/dashboard")) {
      payload = {
        patient_language_counts: {},
        monthly_sales: [],
        totals_by_method: { cash_minor: 0, atm_minor: 0, credit_minor: 0, total_minor: 0 },
        average_monthly_minor: 0,
        projections: {
          basis_months: 3,
          conservative_minor: 0,
          expected_minor: 0,
          optimistic_minor: 0,
        },
      };
    }
    if (path === "/api/medicines" && url.searchParams.has("search")) {
      const term = url.searchParams.get("search")?.toLowerCase() || "";
      payload = medicines.filter((medicine) =>
        [medicine.brand_name, medicine.generic_name, medicine.active_ingredient]
          .some((value) => value.toLowerCase().includes(term)),
      );
    }
    if (path === "/api/purchase-orders" && request.method() === "GET") {
      payload = order ? [order] : [];
    }
    if (path === "/api/purchase-orders" && request.method() === "POST") {
      const body = request.postDataJSON() as {
        lines: Array<{ medicine_id: string; quantity_packs: number }>;
      };
      order = {
        id: "order-1",
        order_number: "PO-20261216-ABCDEF12",
        status: "draft",
        total_packs: body.lines.reduce((sum, line) => sum + line.quantity_packs, 0),
        lines: body.lines.map((line, index) => {
          const medicine = medicines.find((item) => item.id === line.medicine_id)!;
          return {
            id: `line-${index}`,
            medicine_id: medicine.id,
            brand_name: medicine.brand_name,
            generic_name: medicine.generic_name,
            pack_size: medicine.pack_size,
            quantity_packs: line.quantity_packs,
          };
        }),
      };
      payload = order;
    }
    if (path === "/api/purchase-orders/order-1" && request.method() === "GET") payload = order;
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(payload),
    });
  });

  await page.goto("/");
  await page.getByRole("button", { name: "Purchase Orders", exact: true }).click();
  const search = page.getByRole("combobox", { name: "Find medicine" });
  const packs = page.getByRole("spinbutton", { name: "Number of Packs" });

  await search.fill("A");
  await expect(page.locator(".medicine-option")).toHaveCount(2);
  await search.press("Enter");
  await expect(packs).toBeFocused();
  await packs.fill("3");
  await packs.press("Enter");
  await expect(page.getByRole("cell", { name: "Amoxicillin Brand", exact: true })).toBeVisible();

  await search.fill("Amox");
  await expect(page.locator(".medicine-option")).toHaveCount(2);
  await search.press("ArrowDown");
  await search.press("Enter");
  await expect(packs).toBeFocused();
  await packs.fill("4");
  await packs.press("Enter");

  await search.fill("Amoxicillin Brand");
  await expect(page.locator(".medicine-option")).toHaveCount(1);
  await search.press("Enter");
  await packs.fill("2");
  await packs.press("Enter");
  await expect(page.getByRole("row")).toHaveCount(4);
  await expect(page.getByText("Total packs: 9")).toBeVisible();

  await search.fill("Amoxicillin Brand");
  await expect(page.locator(".medicine-option")).toHaveCount(1);
  await search.press("Enter");
  await packs.fill("1000000");
  await packs.press("Enter");
  await expect(page.getByRole("alert")).toHaveText("Combined packs for this medicine cannot exceed 1,000,000");
  await expect(page.getByText("Total packs: 9")).toBeVisible();

  await page.getByRole("spinbutton", { name: "Packs for Amoxicillin Brand" }).fill("7");
  await expect(page.getByText("Total packs: 11")).toBeVisible();
  await page.getByRole("button", { name: "Remove Amoxil Brand" }).click();
  await expect(page.getByText("Total packs: 7")).toBeVisible();

  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(page.getByText("Draft PO-20261216-ABCDEF12 saved")).toBeVisible();
  await page.getByLabel("Saved purchase order").selectOption("order-1");
  await page.getByRole("button", { name: "Open draft" }).click();
  await expect(page.getByText("Opened PO-20261216-ABCDEF12")).toBeVisible();
  page.once("dialog", (dialog) => void dialog.accept());
  await page.getByRole("button", { name: "Delete draft" }).click();
  await expect(page.getByLabel("Saved purchase order")).toHaveValue("");
  const pageOverflows = await page.locator("html").evaluate(
    (element) => element.scrollWidth > element.clientWidth + 1,
  );
  expect(pageOverflows).toBe(false);
});

test("medicine database previews imports before confirmation and reports results", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("skemtron_token", "medicine-import-test-token"));
  let importedPayload: unknown = null;
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    let payload: unknown = [];
    if (url.pathname === "/api/auth/me") payload = { username: "test-user" };
    if (url.pathname.endsWith("/health")) payload = { status: "ok" };
    if (url.pathname.endsWith("/supplier-payments")) {
      payload = { totals: { paid_minor: 0, outstanding_minor: 0 }, suppliers: [] };
    }
    if (url.pathname === "/api/medicines/count") payload = { count: 0 };
    if (url.pathname.endsWith("/analytics/dashboard")) {
      payload = {
        patient_language_counts: {},
        monthly_sales: [],
        totals_by_method: { cash_minor: 0, atm_minor: 0, credit_minor: 0, total_minor: 0 },
        average_monthly_minor: 0,
        projections: {
          basis_months: 3,
          conservative_minor: 0,
          expected_minor: 0,
          optimistic_minor: 0,
        },
      };
    }
    if (url.pathname === "/api/medicines/import/preview") {
      payload = {
        records: [{
          brand_name: "Imported Medicine",
          generic_name: "Example generic",
          active_ingredient: "Example ingredient",
          strength: "10 mg",
          dosage_form: "Tablet",
          pack_size: "10 tablets",
          manufacturer: "Example Labs",
          duplicate: false,
        }],
        rows_read: 1,
        skipped: 0,
        duplicates: 0,
        failed: 0,
        failures: [],
      };
    }
    if (url.pathname === "/api/medicines/import" && request.method() === "POST") {
      importedPayload = request.postDataJSON();
      payload = { imported: 1, skipped: 0, duplicates: 0, failed: 0, errors: [] };
    }
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(payload),
    });
  });

  await page.goto("/");
  await page.getByRole("button", { name: "Medicines", exact: true }).click();
  await page.getByLabel("Medicine database files").setInputFiles({
    name: "catalog.xlsx",
    mimeType: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    buffer: Buffer.from("test workbook"),
  });
  await page.getByRole("button", { name: "Preview import" }).click();
  await expect(page.getByText("Imported Medicine")).toBeVisible();
  await page.getByRole("button", { name: "Confirm import" }).click();
  await expect(page.getByText("Imported: 1")).toBeVisible();
  expect(importedPayload).toEqual({
    records: [{
      brand_name: "Imported Medicine",
      generic_name: "Example generic",
      active_ingredient: "Example ingredient",
      strength: "10 mg",
      dosage_form: "Tablet",
      pack_size: "10 tablets",
      manufacturer: "Example Labs",
    }],
  });
});
