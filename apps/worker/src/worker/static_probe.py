"""Stale deploys and how missing static files are answered (A7, D145).

A single-page app's HTML names its scripts by content hash (main.3f9a1c2b.js). A deploy
replaces them. A browser that kept the old HTML (no Cache-Control on it, or a long max-age)
asks for the old script; a server whose fallback answers every unknown path with the app's
HTML returns that page with 200 instead of a 404, the browser runs HTML as JavaScript
("Unexpected token '<'"), and the page stays blank until the visitor reloads by hand.

The probe, once per run on the start page ($0, two to four GETs, same origin, through the page
so the run's network guard sees them): for each folder the page's own scripts and stylesheets
come from, ask for a file that can't exist next to them. 200 with text/html is a finding;
when the HTML page itself may be cached and loads hashed bundles, it is high.
"""

import re
import secrets
from urllib.parse import urljoin, urlsplit

from playwright.sync_api import BrowserContext
from playwright.sync_api import Error as PlaywrightError

from worker.report import StaticProbe
from worker.verify import NAVIGATION_TIMEOUT_MS, wait_until_quiet

MAX_FOLDERS = 3  # asset folders probed per run
HTML_MAX_AGE_S = 600  # an HTML page cached longer than this outlives a deploy

# The page's own scripts and stylesheets (same origin as the page).
ASSETS_JS = """() => {
  const urls = [];
  for (const s of document.querySelectorAll('script[src]')) urls.push(s.src);
  for (const l of document.querySelectorAll('link[rel~="stylesheet"][href]')) urls.push(l.href);
  return urls.filter((u) => { try { return new URL(u).origin === location.origin; }
                              catch (e) { return false; } });
}"""

# Status and type of a GET, read through the page (the run's guard and read-only rules apply).
FETCH_JS = """async (url) => {
  try {
    const r = await fetch(url, { cache: 'no-store', credentials: 'same-origin' });
    const type = r.headers.get('content-type') || '';
    try { await r.body?.cancel(); } catch (e) {}
    return { status: r.status, content_type: type };
  } catch (e) {
    return { status: null, content_type: '' };
  }
}"""

# The HTML page's own Cache-Control, from a fresh copy: a second visit in the same browser is
# often a 304 revalidation, and a 304 doesn't repeat the header.
HTML_CACHE_JS = """async () => {
  try {
    const r = await fetch(location.href, { cache: 'no-store', credentials: 'same-origin',
                                           headers: { Accept: 'text/html' } });
    try { await r.body?.cancel(); } catch (e) {}
    return r.headers.get('cache-control');
  } catch (e) {
    return null;
  }
}"""

# A file name with a content hash: 8 to 32 letters and digits (both) before the extension.
HASHED = re.compile(r"[.\-_]([A-Za-z0-9_-]{8,32})\.(?:m?js|css)$")


def is_hashed(url: str) -> bool:
    match = HASHED.search(urlsplit(url).path)
    if not match:
        return False
    tag = match.group(1)
    return any(c.isdigit() for c in tag) and any(c.isalpha() for c in tag)


def folders(asset_urls: list[str]) -> list[tuple[str, str]]:
    """(folder path ending in "/", extension) for each distinct folder of scripts or styles."""
    found: list[tuple[str, str]] = []
    for url in asset_urls:
        path = urlsplit(url).path
        if "." not in path.rsplit("/", 1)[-1]:
            continue  # no extension: a module id, not a file
        ext = ".css" if path.endswith(".css") else ".js"
        folder = path.rsplit("/", 1)[0] + "/"
        if (folder, ext) not in found:
            found.append((folder, ext))
    return found[:MAX_FOLDERS]


def html_may_outlive_a_deploy(cache_control: str | None) -> bool:
    """Can a browser keep this HTML page past a deploy? Yes without Cache-Control (browsers
    then cache by heuristics), with `immutable`, or with a max-age over HTML_MAX_AGE_S; no with
    no-cache, no-store or a short max-age."""
    if not cache_control:
        return True
    value = cache_control.lower()
    if "no-cache" in value or "no-store" in value:
        return False
    if "immutable" in value:
        return True
    ages = [int(n) for n in re.findall(r"(?:s-)?max-age\s*=\s*(\d+)", value)]
    return not ages or max(ages) > HTML_MAX_AGE_S


def probe_static(context: BrowserContext, url: str) -> StaticProbe | None:
    """Open `url` fresh, note its HTML's Cache-Control and its hashed bundles, and ask for a
    missing file in each of its asset folders. None when the page can't be opened."""
    page = context.new_page()
    try:
        page.goto(url, timeout=NAVIGATION_TIMEOUT_MS)
        wait_until_quiet(page)
        assets = page.evaluate(ASSETS_JS)
        token = secrets.token_hex(4)
        probes = []
        for folder, ext in folders(assets):
            missing = urljoin(page.url, f"{folder}shakedown-missing-{token}{ext}")
            answer = page.evaluate(FETCH_JS, missing)
            probes.append({"url": missing, **answer})
        return StaticProbe(
            page_url=page.url,
            cache_control=page.evaluate(HTML_CACHE_JS),
            hashed_bundle=next((a for a in assets if is_hashed(a)), None),
            probes=probes,
        )
    except PlaywrightError:
        return None
    finally:
        page.close()
