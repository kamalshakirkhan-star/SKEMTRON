import { expect, test } from "@playwright/test";

test("dashboard, suppliers, and reconciliation fit common window widths", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("skemtron_token", "layout-test-token"));
  await page.route("**/api/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    let payload: unknown = [];
    if (path.endsWith("/health")) payload = { status: "ok" };
    if (path.endsWith("/supplier-payments")) {
      payload = { totals: { paid_minor: 0, outstanding_minor: 0 }, suppliers: [] };
    }
    if (path.endsWith("/analytics/dashboard")) {
      payload = {
        patient_language_counts: {},
        monthly_sales: Array.from({ length: 12 }, (_, index) => ({
          month: `2026-${String(index + 1).padStart(2, "0")}`,
          label: `Month ${index + 1}`,
          cash_minor: 10000,
          atm_minor: 5000,
          credit_minor: 2500,
          total_minor: 17500,
          sale_count: 1,
        })),
        totals_by_method: {
          cash_minor: 120000,
          atm_minor: 60000,
          credit_minor: 30000,
          total_minor: 210000,
        },
        average_monthly_minor: 17500,
        projections: {
          basis_months: 3,
          conservative_minor: 47250,
          expected_minor: 52500,
          optimistic_minor: 57750,
        },
      };
    }
    if (path.endsWith("/cash-close/summary")) {
      payload = { cash_minor: 0, atm_minor: 0, credit_minor: 0, total_sale_minor: 0 };
    }
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(payload),
    });
  });

  await page.goto("/");
  await expect(page.locator(".topbar h2")).toHaveText("Management overview");

  for (const width of [800, 390]) {
    await page.setViewportSize({ width, height: 900 });
    for (const [module, heading] of [
      ["Dashboard", "Management overview"],
      ["Suppliers", "Suppliers"],
      ["Reconciliation", "Reconciliation"],
    ]) {
      await page.getByRole("button", { name: module, exact: true }).click();
      await expect(page.locator(".topbar h2")).toHaveText(heading);
      const contentOverflows = await page
        .locator(".content")
        .evaluate((element) => element.scrollWidth > element.clientWidth + 1);
      expect(contentOverflows, `${module} overflows at ${width}px`).toBe(false);
    }
  }
});
