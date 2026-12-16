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

  for (const width of [1440, 800, 390]) {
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

test("supplier search results can be selected to filter payment history", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("skemtron_token", "layout-test-token"));
  const supplier = {
    id: "supplier-1",
    code: "SKEM042",
    name: "Al Zahra Medical Supplies",
    phone: "+966-50-1234567",
    phone_secondary: null,
    vat_number: "300123456700003",
    representative_name: "Hassan",
    representative_phone: "+966-55-1234567",
  };
  await page.route("**/api/**", async (route) => {
    const url = new URL(route.request().url());
    let payload: unknown = [];
    if (url.pathname === "/api/suppliers" && url.searchParams.has("search")) {
      payload = [supplier];
    }
    if (url.pathname.endsWith("/supplier-payments")) {
      payload = { totals: { paid_minor: 0, outstanding_minor: 0 }, suppliers: [] };
    }
    if (url.pathname.endsWith("/analytics/dashboard")) {
      payload = {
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
    }
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(payload),
    });
  });

  await page.goto("/");
  await page.getByRole("button", { name: "Suppliers", exact: true }).click();
  await page.getByPlaceholder("Name, supplier code, VAT number, or phone").fill("Zahra");
  const result = page.getByRole("button", { name: /Al Zahra Medical Supplies/ });
  await expect(result).toBeVisible();
  await result.click();

  await expect(result).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("heading", { name: "Al Zahra Medical Supplies · payments" })).toBeVisible();
});

test("expired saved token returns the user to sign in", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("skemtron_token", "expired-token"));
  await page.route("**/api/auth/me", (route) =>
    route.fulfill({
      status: 401,
      contentType: "application/json",
      body: JSON.stringify({ detail: "Invalid or expired token" }),
    }),
  );

  await page.goto("/");

  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await expect(page.getByText(/Your sign-in has expired/)).toBeVisible();
  await expect
    .poll(() => page.evaluate(() => localStorage.getItem("skemtron_token")))
    .toBeNull();
});

test("supplier registration recovers from an expired token without losing form entries", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("skemtron_token", "expired-token"));
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.pathname === "/api/auth/me") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ username: "test-user" }),
      });
    }
    if (url.pathname === "/api/suppliers" && request.method() === "POST") {
      return route.fulfill({
        status: 401,
        contentType: "application/json",
        body: JSON.stringify({ detail: "Invalid or expired token" }),
      });
    }
    if (url.pathname === "/api/auth/login" && request.method() === "POST") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ access_token: "refreshed-token", expires_in_minutes: 480 }),
      });
    }

    let payload: unknown = [];
    if (url.pathname.endsWith("/supplier-payments")) {
      payload = { totals: { paid_minor: 0, outstanding_minor: 0 }, suppliers: [] };
    }
    if (url.pathname.endsWith("/analytics/dashboard")) {
      payload = {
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
    }
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(payload),
    });
  });

  await page.goto("/");
  await page.getByRole("button", { name: "Suppliers", exact: true }).click();
  await page.getByRole("textbox", { name: "Name", exact: true }).fill("Test Medical Supplies");
  await page.getByLabel("Phone 1").fill("5551234567");
  await page.getByRole("button", { name: "Register", exact: true }).click();

  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await page.getByLabel("Username").fill("test-user");
  await page.getByLabel("Password").fill("valid-password");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();

  await expect(page.getByRole("textbox", { name: "Name", exact: true })).toHaveValue("Test Medical Supplies");
  await expect(page.getByLabel("Phone 1")).toHaveValue("5551234567");
});
