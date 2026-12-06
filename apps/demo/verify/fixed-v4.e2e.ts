import { expect, test } from "@playwright/test";

/**
 * Benchmark v4 (run 10, after the owner's "do everything"): two more real but unplanted bugs
 * from docs/DEEP_REVIEW_RUN10.md, fixed in BOTH builds.
 */

test("fixed (v4, N1): a failed checkout moves focus to the first field with an error", async ({ page }) => {
  await page.goto("/checkout");
  await page.getByRole("button", { name: "Place order" }).click();
  await expect(page.getByLabel("Full name")).toBeFocused();
  await expect(page.getByLabel("Full name")).toHaveAttribute("aria-invalid", "true");
});

test("fixed (v4, L1): fixing a field clears its error", async ({ page }) => {
  await page.goto("/checkout");
  await page.getByRole("button", { name: "Place order" }).click();
  await expect(page.getByText("Enter your name.")).toBeVisible();
  await page.getByLabel("Full name").fill("Ada Lovelace");
  await expect(page.getByText("Enter your name.")).toHaveCount(0);
  await expect(page.getByLabel("Full name")).not.toHaveAttribute("aria-invalid", /.*/);
  await expect(page.getByText("Enter a valid email address.")).toBeVisible(); // others stay
});
