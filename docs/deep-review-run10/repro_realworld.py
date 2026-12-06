"""Run 10 hand check of the real-world deep runs: reproduce the verified agent reports that
aren't the run's target bug, at the app's pre-fix commit.

    cd apps/worker && uv run python ../realworld/realworld.py start IT-2   # (or IT-4, RA-2)
    cd apps/worker && uv run python ../../docs/deep-review-run10/repro_realworld.py IT-2

Prints measurements only (no screenshots: the apps' pages are third-party content). Read-only:
it only uses the apps' own UI on this Mac.
"""

import sys

from playwright.sync_api import sync_playwright

PORTS = {"IT-2": 5302, "IT-4": 5304, "RA-1": 5311, "RA-2": 5312}


def it2(page, base):
    page.goto(f"{base}/ipv4-address-converter")
    page.wait_for_timeout(800)
    fields = page.evaluate(
        """() => [...document.querySelectorAll('input')].map(i => ({
          value: i.value, readOnly: i.readOnly }))"""
    )
    print("IT-2 inputs (value, readOnly):", [(f["value"][:24], f["readOnly"]) for f in fields])
    text = page.locator("body").inner_text()
    print("IT-2 'or event in ipv6' present:", "or event in ipv6" in text)
    print("IT-2 'Ipv4 address converter' heading:", page.locator("h1").first.inner_text())
    page.get_by_role("button", name="Toggle menu").first.click()
    page.wait_for_timeout(500)
    aside = page.evaluate(
        """() => { const a = document.querySelector('aside, .n-layout-sider');
          if (!a) return null; const r = a.getBoundingClientRect();
          return { width: Math.round(r.width), visibility: getComputedStyle(a).visibility,
            ariaHidden: a.getAttribute('aria-hidden'), inert: a.hasAttribute('inert'),
            focusable: [...a.querySelectorAll('a[href], button')].filter(e => e.tabIndex >= 0).length }; }"""
    )
    print("IT-2 collapsed sidebar:", aside)


def it4(page, base):
    page.goto(f"{base}/case-converter")
    page.wait_for_timeout(800)
    page.locator("textarea, input").first.fill("version2 release 10")
    page.wait_for_timeout(400)
    values = page.evaluate("() => [...document.querySelectorAll('input')].map(i => i.value)")
    print("IT-4 case converter outputs:", [v for v in values if v][:8])
    page.goto(f"{base}/url-parser")
    page.wait_for_timeout(800)
    text = page.locator("body").inner_text()
    print("IT-4 url-parser mentions origin:", "origin" in text.lower(),
          "| has an Origin label:", "Origin" in [t.strip() for t in text.splitlines()])
    page.goto(f"{base}/about")
    page.wait_for_timeout(800)
    print("IT-4 'the the' on /about:", "the the" in page.locator("body").inner_text())
    page.goto(f"{base}/hash-text")
    page.wait_for_timeout(800)
    page.evaluate("() => localStorage.setItem('locale', 'fr')")
    page.reload()
    page.wait_for_timeout(1000)
    print("IT-4 html lang with the UI in French:", page.evaluate("document.documentElement.lang"),
          "| search label:", page.get_by_text("Rechercher").count() > 0)
    page.set_viewport_size({"width": 768, "height": 1024})
    page.goto(f"{base}/")
    page.wait_for_timeout(1000)
    coffee = page.evaluate(
        """() => { const el = [...document.querySelectorAll('a, button')]
            .find(e => /coffee/i.test(e.textContent || ''));
          if (!el) return null; const r = el.getBoundingClientRect();
          return { right: Math.round(r.right), height: Math.round(r.height), screen: innerWidth }; }"""
    )
    print("IT-4 'Buy me a coffee' at 768 px:", coffee)
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{base}/token-generator")
    page.wait_for_timeout(1000)
    overlap = page.evaluate(
        """() => { const sw = [...document.querySelectorAll('.n-switch')].map(e => e.getBoundingClientRect());
          const labels = [...document.querySelectorAll('label, .n-form-item-label')]
            .filter(l => /numbers|symbols/i.test(l.textContent)).map(l => l.getBoundingClientRect());
          return labels.some(l => sw.some(s => s.left < l.right && s.right > l.left &&
                                                 s.top < l.bottom && s.bottom > l.top)); }"""
    )
    print("IT-4 token generator at 390 px: a switch overlaps the Numbers/Symbols labels:", overlap)


def ra2(page, base):
    page.goto(f"{base}/#/login")  # the demo accepts demo / demo
    page.wait_for_timeout(2000)
    page.locator("input[name=username]").fill("demo")
    page.locator("input[name=password]").fill("demo")
    page.locator("button[type=submit]").click()
    page.wait_for_timeout(4000)
    text = page.locator("body").inner_text()
    import re

    print("RA-2 dashboard amounts like '335.94$':", re.findall(r"\b\d+\.\d\d\$", text)[:3],
          "| like '$335.94':", re.findall(r"\$\d+\.\d\d", text)[:2])
    page.set_viewport_size({"width": 390, "height": 844})
    for path in ("/#/invoices", "/#/orders/1", "/#/products/1"):
        page.goto(f"{base}{path}")
        page.wait_for_timeout(2500)
        print(f"RA-2 {path} at 390 px: page width",
              page.evaluate("document.documentElement.scrollWidth"))
    page.goto(f"{base}/#/orders")
    page.wait_for_timeout(2500)
    title = page.evaluate(
        """() => { const t = document.querySelector('#react-admin-title') || document.querySelector('header h6');
          return t ? [t.textContent, t.scrollWidth, t.clientWidth] : null; }"""
    )
    print("RA-2 app bar title (text, scrollWidth, clientWidth):", title)


CHECKS = {"IT-2": it2, "IT-4": it4, "RA-2": ra2}

if __name__ == "__main__":
    bug = sys.argv[1]
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        CHECKS[bug](page, f"http://localhost:{PORTS[bug]}")
        browser.close()
