import { test, expect } from "@playwright/test";

test("login screen renders", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  await expect(page.getByText("SKEMTRON TECHNOLOGIES")).toBeVisible();
});
