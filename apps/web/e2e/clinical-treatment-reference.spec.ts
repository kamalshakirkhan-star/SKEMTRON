import { expect, test } from "@playwright/test";

test("clinical reference focuses diagnosis search and displays source-cited verified treatment", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("skemtron_token", "clinical-reference-test-token"));
  const treatment = {
    id: "treatment-1",
    reference_book_id: "book-1",
    diagnosis: "Fixture condition",
    synonyms: ["Fixture alias"],
    generic_name: "Fixture compound",
    brand_name: null,
    strength: "Fixture strength",
    dose: "Fixture dose",
    route: "Fixture route",
    frequency: "Fixture frequency",
    duration: "Fixture duration",
    patient_category: "adult",
    weight_based_dose: null,
    treatment_option: "Fixture option",
    maximum_dose: null,
    safety_notes: null,
    source_page: 14,
    reference_title: "Synthetic fixture book",
    reference_edition: "Fixture edition",
    reference_year: 2025,
    potentially_outdated: false,
    verified: true,
  };

  await page.route("**/api/**", async (route) => {
    const url = new URL(route.request().url());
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
    if (path === "/api/clinical-reference/books") payload = [];
    if (path === "/api/clinical-reference/search" && url.searchParams.has("q")) payload = [treatment];
    await route.fulfill({ json: payload });
  });

  await page.goto("/");
  await page.getByRole("button", { name: "Clinical Treatment Reference" }).click();
  const diagnosis = page.getByLabel("Diagnosis");
  await expect(diagnosis).toBeFocused();
  await diagnosis.fill("F");
  await expect(page.getByRole("button", { name: "Fixture condition", exact: true })).toBeVisible();
  await diagnosis.fill("Fixture condition");
  await diagnosis.press("Enter");

  await expect(page.getByRole("heading", { name: "DIAGNOSIS: FIXTURE CONDITION" })).toBeVisible();
  await expect(page.getByText("Dose: Fixture dose")).toBeVisible();
  await expect(page.getByText(/Synthetic fixture book, Fixture edition \(2025\), page 14/)).toBeVisible();
  await expect(page.getByText(/not an authorized prescription/i)).toBeVisible();
});
