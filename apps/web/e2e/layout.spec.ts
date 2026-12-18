import { expect, test } from "@playwright/test";

test("key modules fit desktop and responsive window widths", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("skemtron_token", "layout-test-token"));
  await page.route("**/api/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    let payload: unknown = [];
    if (/^\/api\/reconciliation\/monthly\/\d+\/\d+$/.test(path)) {
      return route.fulfill({
        status: 404,
        contentType: "application/json",
        body: JSON.stringify({ detail: "Monthly reconciliation sheet not found" }),
      });
    }
    if (path.endsWith("/health")) payload = { status: "ok" };
    if (path.endsWith("/supplier-payments")) {
      payload = { totals: { paid_minor: 0, outstanding_minor: 0 }, suppliers: [] };
    }
    if (path === "/api/patients") {
      payload = Array.from({ length: 8 }, (_, index) => ({
        id: `patient-${index}`,
        code: `PT${index}`,
        full_name: `Patient ${index}`,
        phone: `05550000${index}`,
        primary_language: "English",
        marketing_consent: false,
      }));
    }
    if (path === "/api/suppliers") {
      payload = Array.from({ length: 6 }, (_, index) => ({
        id: `supplier-${index}`,
        code: `SUP${index}`,
        name: `Supplier ${index}`,
        phone: `05550000${index}`,
        phone_secondary: null,
        vat_number: null,
        representative_name: null,
        representative_phone: null,
      }));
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
    if (path === "/api/reconciliation/monthly") payload = [];
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(payload),
    });
  });

  await page.goto("/");
  await expect(page.locator(".topbar h2")).toHaveText("Management overview");
  await expect(page.getByRole("button", { name: "Procurement", exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Purchase Orders", exact: true })).toBeVisible();
  const patientSearch = page.getByPlaceholder("Search by mobile number, series code, or full name");
  await patientSearch.fill("P");
  await expect(page.locator(".dashboard-finder .autocomplete-option").first()).toBeVisible();
  await patientSearch.fill("");

  for (const width of [1366, 800, 390]) {
    await page.setViewportSize({ width, height: width === 1366 ? 768 : 900 });
    for (const [module, heading] of [
      ["Dashboard", "Management overview"],
      ["Patients", "Patients"],
      ["Suppliers", "Suppliers"],
      ["Reconciliation", "Reconciliation"],
      ["Reports", "Reports"],
    ]) {
      await page.getByRole("button", { name: module, exact: true }).click();
      await expect(page.locator(".topbar h2")).toHaveText(heading);
      const contentOverflows = await page
        .locator(".content")
        .evaluate((element) => element.scrollWidth > element.clientWidth + 1);
      expect(contentOverflows, `${module} overflows at ${width}px`).toBe(false);
      if (width === 1366) {
        const verticalOverflow = await page
          .locator(".content")
          .evaluate((element) => element.scrollHeight - element.clientHeight);
        expect(verticalOverflow, `${module} requires unnecessary page scrolling`).toBeLessThanOrEqual(20);
      }
    }
  }
  await expect(page.getByText("Procurement Report", { exact: true })).toHaveCount(0);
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
  await page.getByPlaceholder("Name, supplier code, VAT number, or phone").fill("A");
  const result = page.getByRole("option", { name: /Al Zahra Medical Supplies/ });
  await expect(result).toBeVisible();
  await result.click();

  await expect(page.locator(".selected-supplier-note")).toContainText("Al Zahra Medical Supplies");
  await expect(page.getByRole("heading", { name: "Al Zahra Medical Supplies · payments" })).toBeVisible();
});

test("patient autocomplete starts on the first character and supports keyboard selection", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("skemtron_token", "patient-autocomplete-test-token"));
  const patients = [
    { id: "p1", code: "AB001", full_name: "Abdul Rahman", phone: "0555000001", primary_language: "English", marketing_consent: false },
    { id: "p2", code: "AB002", full_name: "Abdul Kareem", phone: "0555000002", primary_language: "English", marketing_consent: false },
  ];
  await page.route("**/api/**", async (route) => {
    const url = new URL(route.request().url());
    let payload: unknown = [];
    if (url.pathname === "/api/auth/me") payload = { username: "test-user" };
    if (url.pathname.endsWith("/health")) payload = { status: "ok" };
    if (url.pathname === "/api/patients") payload = patients;
    if (url.pathname.endsWith("/supplier-payments")) {
      payload = { totals: { paid_minor: 0, outstanding_minor: 0 }, suppliers: [] };
    }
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
    await route.fulfill({ json: payload });
  });

  await page.goto("/");
  const search = page.getByPlaceholder("Search by mobile number, series code, or full name");
  await search.fill("A");
  const firstResult = page.getByRole("option", { name: /Abdul Rahman/ });
  await expect(firstResult).toBeVisible();
  await search.press("ArrowDown");
  await search.press("Enter");
  await expect(page.locator(".topbar h2")).toHaveText("Patients");
  await expect(page.getByPlaceholder("Code, full name, or mobile number")).toHaveValue("Abdul Kareem");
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

test("the desktop shell can select its own local API port", async ({ page }) => {
  const apiOrigin = "http://127.0.0.1:8123";
  let healthRequestSeen = false;
  await page.addInitScript(() => localStorage.setItem("skemtron_token", "layout-test-token"));
  await page.route("**/api/**", async (route) => {
    const url = new URL(route.request().url());
    expect(url.origin).toBe(apiOrigin);
    if (url.pathname === "/api/health") healthRequestSeen = true;
    const payload = url.pathname.endsWith("/supplier-payments")
      ? { totals: { paid_minor: 0, outstanding_minor: 0 }, suppliers: [] }
      : url.pathname.endsWith("/analytics/dashboard")
        ? {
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
          }
        : url.pathname === "/api/health"
          ? { status: "ok" }
          : [];
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(payload),
    });
  });

  await page.goto(`/?api=${encodeURIComponent(apiOrigin)}`);
  await expect(page.getByRole("heading", { name: "Management overview" })).toBeVisible();
  expect(healthRequestSeen).toBe(true);
});

test("login distinguishes service errors from invalid credentials", async ({ page }) => {
  await page.route("**/api/**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === "/api/auth/login") {
      return route.fulfill({
        status: 503,
        contentType: "application/json",
        body: JSON.stringify({ detail: "Database unavailable" }),
      });
    }
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(url.pathname.endsWith("/health") ? { status: "ok" } : []),
    });
  });

  await page.goto("/");
  await page.getByLabel("Username").fill("test-user");
  await page.getByLabel("Password").fill("test-password");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();

  await expect(page.getByText("Sign-in failed (HTTP 503). Please try again.")).toBeVisible();
  await expect(page.getByText("Invalid username or password")).toHaveCount(0);
});

test("local service status recovers and reloads after reconnection", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("skemtron_token", "layout-test-token"));
  let healthRequests = 0;
  await page.route("**/api/**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === "/api/health") {
      healthRequests += 1;
      return route.fulfill({
        status: healthRequests <= 2 ? 503 : 200,
        contentType: "application/json",
        body: JSON.stringify({ status: healthRequests <= 2 ? "unavailable" : "ok" }),
      });
    }
    if (url.pathname === "/api/auth/me") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ username: "test-user" }),
      });
    }
    const payload = url.pathname.endsWith("/supplier-payments")
      ? { totals: { paid_minor: 0, outstanding_minor: 0 }, suppliers: [] }
      : url.pathname.endsWith("/analytics/dashboard")
        ? {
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
          }
        : [];
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(payload),
    });
  });

  await page.goto("/");
  await expect(page.locator(".status-row")).toHaveText("Local offline");
  await page.evaluate(() => window.dispatchEvent(new Event("online")));
  await expect(page.locator(".status-row")).toHaveText("Local online");
  expect(healthRequests).toBeGreaterThan(1);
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
