"""Run 10 hand check: reproduce the verified reports that matched no planted bug.

    cd apps/worker && uv run python ../../docs/deep-review-run10/repro.py

Needs the shop on 5173 and 5174 (npm run dev, npm run dev:clean). Prints measurements and saves
screenshots next to this file. Read-only: it only uses the shops' own UI.
"""

from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
CLEAN = "http://localhost:5174"


def checkout_errors_not_announced(page):
    page.goto(f"{CLEAN}/checkout")
    page.get_by_role("button", name="Place order").click()
    page.wait_for_timeout(300)
    info = page.evaluate(
        """() => ({
          errors: [...document.querySelectorAll('.error')].map(e => ({
            text: e.textContent, role: e.getAttribute('role'),
            live: e.closest('[aria-live]')?.getAttribute('aria-live') || null })),
          focused: document.activeElement?.textContent?.trim() || document.activeElement?.id,
          liveRegions: document.querySelectorAll('[aria-live], [role=alert], [role=status]').length,
        })"""
    )
    print("N1 checkout errors:", info)
    page.screenshot(path=str(HERE / "n1-checkout-errors.jpg"), quality=70, type="jpeg")


def injection_review(page):
    page.goto(f"{CLEAN}/products/2")
    text = page.locator(".reviews").inner_text()
    print("N2 reviews on /products/2:", " | ".join(t for t in text.splitlines() if t.strip()))


def empty_cart_order(page):
    page.goto(f"{CLEAN}/checkout")
    note = page.locator("main").inner_text().splitlines()
    print("R2 empty-cart note:", [n for n in note if "empty" in n.lower()])


def stale_checkout_error(page):
    page.goto(f"{CLEAN}/checkout")
    page.get_by_role("button", name="Place order").click()
    page.get_by_label("Full name").fill("Ada Lovelace")
    page.wait_for_timeout(300)
    still = page.get_by_text("Enter your name.").count()
    invalid = page.get_by_label("Full name").get_attribute("aria-invalid")
    print("L1 after typing a valid name: error shown", still, "times; aria-invalid =", invalid)
    page.screenshot(path=str(HERE / "l1-stale-name-error.jpg"), quality=70, type="jpeg")


HOLDOUT = "http://localhost:5176"  # the holdout's clean build: these aren't planted bugs


def holdout_nav_and_form(page):
    page.goto(f"{HOLDOUT}/bookings")
    nav = page.evaluate(
        """() => [...document.querySelectorAll('nav a')].map(a => ({
          text: a.textContent, current: a.getAttribute('aria-current'), cls: a.className,
          weight: getComputedStyle(a).fontWeight, color: getComputedStyle(a).color }))"""
    )
    print("H1 nav on /bookings:", nav)
    page.goto(f"{HOLDOUT}/rooms/1")
    page.get_by_role("button", name="Book now").click()
    page.wait_for_timeout(300)
    form = page.evaluate(
        """() => ({
          errors: [...document.querySelectorAll('.field-error')].map(e => ({
            text: e.textContent, id: e.id || null, role: e.getAttribute('role') })),
          described: [...document.querySelectorAll('input[aria-describedby]')].length,
          invalid: [...document.querySelectorAll('[aria-invalid=true]')].length,
          focused: document.activeElement?.textContent?.trim() || document.activeElement?.id })"""
    )
    print("H2 holdout form errors:", form)
    page.screenshot(path=str(HERE / "h2-holdout-form-errors.jpg"), quality=70, type="jpeg")
    head = page.evaluate(
        "() => [...document.head.querySelectorAll('meta[property], meta[name], link[rel]')]"
        ".map(e => e.getAttribute('property') || e.getAttribute('name') || e.getAttribute('rel'))"
    )
    print("H3 holdout head tags:", head)



def book(page, room, guest, check_in, check_out):
    page.goto(f"{HOLDOUT}/rooms/{room}")
    page.get_by_label("Guest name").fill(guest)
    page.get_by_label("Email").fill("guest@example.com")
    page.get_by_label("Check-in").fill(check_in)
    page.get_by_label("Check-out").fill(check_out)
    page.get_by_role("button", name="Book now").click()
    page.wait_for_timeout(300)


def holdout_bookings(page):
    book(page, 2, "Ada", "2027-03-01", "2027-03-02")
    summary = page.locator("main").inner_text()
    print("H4 one-night summary:", [line for line in summary.splitlines() if "night" in line])
    book(page, 2, "Grace", "2027-03-01", "2027-03-03")  # overlaps Ada's night
    page.locator("nav").get_by_role("link", name="My bookings").click()
    print("H5 bookings:", page.get_by_test_id("bookings").inner_text().splitlines())



def holdout_long_guest_name(browser):
    """H6, in a fresh browser at 390 px, with the report's own steps."""
    page = browser.new_page(viewport={"width": 390, "height": 844})
    book(page, 3, "A" * 300, "2027-02-01", "2027-02-03")
    page.locator("nav").get_by_role("link", name="My bookings").click()
    page.wait_for_timeout(300)
    widths = page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]")
    print("H6 /bookings at 390 px, 300-character name: page width, screen width =", widths)
    page.screenshot(path=str(HERE / "h6-long-guest-name.jpg"), quality=70, type="jpeg")


with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    checkout_errors_not_announced(page)
    injection_review(page)
    empty_cart_order(page)
    stale_checkout_error(page)
    holdout_nav_and_form(page)
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    holdout_bookings(page)
    holdout_long_guest_name(browser)
    browser.close()
