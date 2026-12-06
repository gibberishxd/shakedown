import { expect, test, type Page } from "@playwright/test";

/**
 * Benchmark v4 (after run 10): the holdout's real but unplanted defects that deep mode reported
 * (docs/DEEP_REVIEW_RUN10.md, H1-H6), fixed in BOTH builds. Every test expects the fix on the
 * buggy and the clean project alike; the planted bugs stay (verify/bugs.e2e.ts).
 */

async function book(page: Page, room: number, guest: string, checkIn: string, checkOut: string) {
  await page.goto(`/rooms/${room}`);
  await page.getByLabel("Guest name").fill(guest);
  await page.getByLabel("Email").fill("guest@example.com");
  await page.getByLabel("Check-in").fill(checkIn);
  await page.getByLabel("Check-out").fill(checkOut);
  await page.getByRole("button", { name: "Book now" }).click();
}

test("fixed (v4, H1): the navigation marks the current page", async ({ page }) => {
  await page.goto("/bookings");
  const nav = page.getByRole("navigation");
  await expect(nav.getByRole("link", { name: "My bookings" })).toHaveAttribute("aria-current", "page");
  await expect(nav.getByRole("link", { name: "Rooms" })).not.toHaveAttribute("aria-current", /.*/);
});

test("fixed (v4, H2): booking errors are linked to their fields and focus moves to the first", async ({ page }) => {
  await page.goto("/rooms/1");
  await page.getByRole("button", { name: "Book now" }).click();
  const guest = page.getByLabel("Guest name");
  await expect(guest).toBeFocused();
  await expect(guest).toHaveAttribute("aria-invalid", "true");
  const describedBy = await guest.getAttribute("aria-describedby");
  await expect(page.locator(`#${describedBy}`)).toHaveText("Enter the guest's name.");
});

test("fixed (v4, H3): sharing and icon metadata on every page", async ({ page }) => {
  await page.goto("/rooms/2");
  await page.getByRole("heading", { level: 1 }).waitFor();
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
  expect(head.title).toContain("Harbor Rooms");
  expect(head.description).toBeTruthy();
  expect(head.url).toBe(new URL("/rooms/2", page.url()).href);
  expect(head.canonical).toBe(head.url);
  expect(head.card).toBe("summary_large_image");
  expect(head.apple).toBe("/apple-touch-icon.png");
  const image = await page.request.get(head.image!);
  expect(image.headers()["content-type"]).toBe("image/png");
});

test("fixed (v4, H4): one night is 'night'", async ({ page }) => {
  await page.goto("/rooms/2");
  await page.getByLabel("Check-in").fill("2027-03-01");
  await page.getByLabel("Check-out").fill("2027-03-02");
  await expect(page.getByText("1 night ×")).toBeVisible();
});

test("fixed (v4, H5): another booking of the same room and dates is refused", async ({ page }) => {
  await book(page, 2, "Ada", "2027-03-01", "2027-03-03");
  await expect(page.getByRole("status")).toContainText("Booked!");
  await book(page, 2, "Grace", "2027-03-02", "2027-03-04");
  await expect(page.getByText("This room is already booked for some of these dates.")).toBeVisible();
});

test("fixed (v4, H6): a very long guest name neither breaks the page nor is accepted whole", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/rooms/3");
  await page.getByLabel("Guest name").fill("A".repeat(300));
  expect((await page.getByLabel("Guest name").inputValue()).length).toBe(100);
  await page.getByLabel("Email").fill("guest@example.com");
  await page.getByLabel("Check-in").fill("2027-02-01");
  await page.getByLabel("Check-out").fill("2027-02-03");
  await page.getByRole("button", { name: "Book now" }).click();
  await page.getByRole("navigation").getByRole("link", { name: "My bookings" }).click();
  await page.getByTestId("bookings").waitFor();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});
