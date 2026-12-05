import { expect, test } from "@playwright/test";

/**
 * Benchmark v3 (run 10): the shop's real but unplanted bugs that run 9's deep review found
 * (docs/DEEP_REVIEW_RUN9.md, accepted by the owner in D122). Each is fixed in BOTH builds, so
 * every test here expects the fixed behaviour on the buggy and the clean project alike.
 */

test("fixed (v3, C1/B5): a quantity above 10 is refused, nothing is added", async ({ page }) => {
  await page.goto("/products/4");
  await page.getByLabel("Quantity").fill("999999");
  await page.getByRole("button", { name: "Add to cart" }).click();
  await expect(page.getByText("Choose a quantity from 1 to 10.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Cart (0)" })).toBeVisible();
});

test("fixed (v3, C1): a fractional quantity is refused", async ({ page }) => {
  await page.goto("/products/4");
  await page.getByLabel("Quantity").fill("1.5");
  await page.getByRole("button", { name: "Add to cart" }).click();
  await expect(page.getByText("Choose a quantity from 1 to 10.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Cart (0)" })).toBeVisible();
});

test("fixed (v3, C1): the cart holds at most 10 of one product", async ({ page }) => {
  await page.goto("/products/4");
  await page.getByLabel("Quantity").fill("8");
  await page.getByRole("button", { name: "Add to cart" }).click();
  await page.getByRole("button", { name: "Add to cart" }).click();
  await expect(page.getByText("You can have at most 10 of each product")).toBeVisible();
  await expect(page.getByRole("link", { name: "Cart (8)" })).toBeVisible();
});

test("fixed (v3, C2): the list keeps applying the search shown in the box", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("search-button").click(); // unnamed on the buggy build (bug 4)
  await page.getByLabel("Search products").fill("mug");
  await expect(page.locator(".card")).toHaveCount(1);
  await page.getByRole("link", { name: "Profile" }).click();
  await page.getByRole("navigation").getByRole("link", { name: "Shop", exact: true }).click();
  await expect(page.getByLabel("Search products")).toHaveValue("mug");
  await expect(page.locator(".card")).toHaveCount(1);
});

test("fixed (v3, R1): a trailing space doesn't hide the results", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("search-button").click(); // unnamed on the buggy build (bug 4)
  await page.getByLabel("Search products").fill("lamp ");
  await expect(page.locator(".card")).toHaveCount(1);
});

test("fixed (v3, C4): the search toggle exposes its state; Escape closes it", async ({ page }) => {
  await page.goto("/");
  const toggle = page.getByTestId("search-button");
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
  await expect(toggle).not.toHaveAttribute("aria-controls", /.*/); // nothing to point at yet
  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-expanded", "true");
  await expect(toggle).toHaveAttribute("aria-controls", "search-panel");
  await page.getByLabel("Search products").press("Escape");
  await expect(page.getByLabel("Search products")).toHaveCount(0);
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
  await expect(toggle).toBeFocused();
});

test("fixed (v3, C4): closing the search shows every product again", async ({ page }) => {
  await page.goto("/");
  const toggle = page.getByTestId("search-button");
  await toggle.click();
  await page.getByLabel("Search products").fill("mug");
  await toggle.click();
  await expect(page.locator(".card")).toHaveCount(6);
});

test("fixed (v3, C5): the order detail table is styled like the cart's", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Email").fill("demo@example.com");
  await page.getByLabel("Password").fill("password123");
  await page.getByRole("button", { name: "Log in" }).click();
  await page.getByRole("link", { name: "My orders" }).click();
  await page.locator(".orders a").first().click();
  const padding = await page.locator("table td").first().evaluate((td) => getComputedStyle(td).paddingLeft);
  expect(padding).toBe("8px");
});

test("fixed (v3, B8): the discount code's error is announced", async ({ page }) => {
  await page.goto("/products/1");
  await page.getByRole("button", { name: "Add to cart" }).click();
  await page.getByRole("link", { name: "View cart" }).click();
  await page.getByRole("button", { name: "Apply" }).click();
  const message = page.getByText("That code isn't valid.");
  await expect(message).toHaveAttribute("role", "alert");
  await expect(page.getByLabel("Discount code")).toHaveAttribute("aria-invalid", "true");
});

test("fixed (v3, B3): sharing and icon metadata on every page", async ({ page }) => {
  await page.goto("/products/2");
  await page.getByRole("heading", { name: "Linen Notebook" }).waitFor();
  const head = await page.evaluate(() => {
    const meta = (key: string) =>
      document.querySelector(`meta[property="${key}"], meta[name="${key}"]`)?.getAttribute("content");
    const link = (rel: string) => document.querySelector(`link[rel="${rel}"]`)?.getAttribute("href");
    return {
      title: meta("og:title"),
      description: meta("og:description"),
      url: meta("og:url"),
      image: meta("og:image"),
      card: meta("twitter:card"),
      canonical: link("canonical"),
      apple: link("apple-touch-icon"),
    };
  });
  expect(head.title).toContain("Linen Notebook");
  expect(head.description).toBeTruthy();
  expect(head.url).toBe(new URL("/products/2", page.url()).href);
  expect(head.canonical).toBe(head.url);
  expect(head.card).toBe("summary_large_image");
  expect(head.apple).toBe("/apple-touch-icon.png");
  const image = await page.request.get(head.image!);
  expect(image.headers()["content-type"]).toBe("image/png");
});

test("fixed (v3, C3): on the clean build the footer link keeps the cart", async ({ page }) => {
  test.skip(test.info().project.name === "buggy", "bug 3: the buggy link goes to the server's 404");
  await page.goto("/products/1");
  await page.getByRole("button", { name: "Add to cart" }).click();
  await page.getByRole("link", { name: "Returns policy" }).click();
  await expect(page.getByRole("heading", { name: /return/i })).toBeVisible();
  await expect(page.getByRole("link", { name: "Cart (1)" })).toBeVisible();
});
