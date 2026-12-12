"""Calls to action that only work in some states of the page (A2, D138).

A sticky header that switches to a "compact" style once the page is scrolled can lay a copy of
its links on top of the real ones, with no link behind the copy. Log in works at the top of the
page and does nothing once it is scrolled. A visitor sees a dead button; a test that only clicks
at the top never does.

The matrix: the start page's primary calls to action (header, navigation and the first screen's
links), each clicked in a fresh page at the top, the middle and the bottom of the page, at each
screen width, with a real mouse click at the CTA's centre (so whatever lies on top takes it, as
it would for a visitor). After the click, anything counts as "something happened": a new URL or
history entry, a request, a visible change on the page, focus moving, a dialog, a new tab. A CTA
dead at some positions and alive at others is a finding; one dead everywhere is left to the
agent (it may be meant to do nothing visible).

Safety: only plain same-site links are clicked (passive mode allows those), and never one the
deny list refuses (log out when signed in, delete, pay...).
"""

from urllib.parse import urlsplit

from playwright.sync_api import BrowserContext, Page
from playwright.sync_api import Error as PlaywrightError

from worker.agent.observe import CSS_PATH_JS
from worker.agent.policy import deny_reason
from worker.report import ClickTrial, DeadClick
from worker.safety.actions import ElementInfo
from worker.urls import is_same_site
from worker.verify import NAVIGATION_TIMEOUT_MS, wait_until_quiet

MAX_CTAS = 6
WATCH_MS = 2000  # how long a click has to show an effect
POLL_MS = 100
POSITIONS = ("top", "middle", "bottom")

CTAS_JS = """(max) => {
  const cssPath = /*CSS_PATH*/;
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
  };
  const inChrome = 'header, nav, [role=banner], [role=navigation]';
  const found = [];
  for (const a of document.querySelectorAll('a[href]')) {
    const href = a.getAttribute('href') || '';
    if (!href || href.startsWith('#') || /^(mailto|tel|javascript):/i.test(href)) continue;
    if (!visible(a)) continue;
    const top = a.getBoundingClientRect().top;
    const primary = a.closest(inChrome) || top < window.innerHeight;
    if (!primary) continue;
    const name = (a.innerText || a.getAttribute('aria-label') || '').trim().replace(/\\s+/g, ' ');
    if (!name) continue;
    found.push({ name: name.slice(0, 60), selector: cssPath(a), href: a.href,
                 chrome: !!a.closest(inChrome), aria_label: a.getAttribute('aria-label') });
  }
  found.sort((x, y) => (y.chrome ? 1 : 0) - (x.chrome ? 1 : 0));
  return found.slice(0, max);
}""".replace("/*CSS_PATH*/", CSS_PATH_JS)

# Watches the page for effects of the next click; read back with WATCH_READ_JS.
WATCH_JS = """([x, y]) => {
  const w = { dom: 0, focus: false, history: false };
  const clicked = document.elementFromPoint(x, y);
  window.__sdWatch = w;
  const visible = (n) => {
    const el = n.nodeType === 1 ? n : n.parentElement;
    if (!el || !el.getBoundingClientRect) return false;
    const r = el.getBoundingClientRect();
    return r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth;
  };
  new MutationObserver((records) => {
    for (const r of records) {
      if (r.type === 'attributes' && (r.attributeName === 'style' || r.attributeName === 'class')
          && r.target.matches && r.target.matches(':hover, :active')) continue;  // press styles
      if (visible(r.target)) w.dom++;
    }
  }).observe(document.documentElement, { subtree: true, childList: true, characterData: true,
                                         attributes: true });
  const was = document.activeElement;
  // Focus landing on what was clicked is no response; focus moving elsewhere (a menu, a
  // dialog, a field) is.
  document.addEventListener('focusin', (e) => {
    const t = e.target;
    if (t !== was && !(clicked && (t === clicked || t.contains(clicked)))) w.focus = true;
  }, true);
  for (const name of ['pushState', 'replaceState']) {
    const original = history[name];
    history[name] = function (...args) { w.history = true; return original.apply(this, args); };
  }
  addEventListener('popstate', () => { w.history = true; });
  addEventListener('hashchange', () => { w.history = true; });
}"""
WATCH_READ_JS = "() => window.__sdWatch || null"

HIT_JS = """([x, y, selector]) => {
  const cssPath = /*CSS_PATH*/;
  const target = document.querySelector(selector);
  const hit = document.elementFromPoint(x, y);
  if (!hit) return { hit: '(nothing)', on_target: false };
  const text = (hit.innerText || hit.textContent || '').trim().replace(/\\s+/g, ' ').slice(0, 40);
  return { hit: `${hit.tagName.toLowerCase()} '${text}' (${cssPath(hit)})`,
           on_target: !!target && (hit === target || target.contains(hit)) };
}""".replace("/*CSS_PATH*/", CSS_PATH_JS)


def primary_ctas(page: Page, max_ctas: int = MAX_CTAS, signed_in: bool = False) -> list[DeadClick]:
    """The page's primary calls to action: same-site links in the header and navigation first,
    then the first screen's. Ones the deny list refuses are left out."""
    try:
        found = page.evaluate(CTAS_JS, max_ctas * 3)
    except PlaywrightError:
        return []
    ctas = []
    for item in found:
        if not is_same_site(item["href"], page.url):
            continue
        info = ElementInfo(
            role="link", name=item["name"], tag="a", href=item["href"],
            aria_label=item.get("aria_label"),
        )  # fmt: skip
        if deny_reason(info, is_demo_target=False, signed_in=signed_in):
            continue
        ctas.append(DeadClick(name=item["name"], selector=item["selector"], href=item["href"]))
        if len(ctas) >= max_ctas:
            break
    return ctas


def cta_matrix(
    context: BrowserContext, url: str, viewports: list[dict], signed_in: bool = False
) -> list[DeadClick]:
    """Click each primary CTA of `url` at the top, middle and bottom of the page, at each
    viewport, in a fresh page each time, and record what happened."""
    results: dict[str, DeadClick] = {}
    for viewport in viewports:
        page = context.new_page()
        try:
            page.set_viewport_size(viewport)
            page.goto(url, timeout=NAVIGATION_TIMEOUT_MS)
            wait_until_quiet(page)
            ctas = primary_ctas(page, signed_in=signed_in)
            scrollable = page.evaluate(
                "() => document.documentElement.scrollHeight > innerHeight * 1.2"
            )
        except PlaywrightError:
            ctas, scrollable = [], False
        finally:
            page.close()
        for cta in ctas:
            entry = results.setdefault(cta.selector, cta)
            for position in POSITIONS if scrollable else POSITIONS[:1]:
                trial = _click_once(context, url, viewport, cta, position)
                if trial is not None:
                    entry.trials.append(trial)
    return list(results.values())


def _click_once(
    context: BrowserContext, url: str, viewport: dict, cta: DeadClick, position: str
) -> ClickTrial | None:
    """One click in a fresh page; None when the CTA isn't on the screen at that position (a
    header that scrolls away is normal)."""
    page = context.new_page()
    requests: list[str] = []
    tabs: list[Page] = []
    dialogs: list[str] = []

    def on_tab(tab: Page) -> None:
        tabs.append(tab)

    try:
        page.set_viewport_size(viewport)
        page.goto(url, timeout=NAVIGATION_TIMEOUT_MS)
        wait_until_quiet(page)
        page.evaluate(
            "(pos) => window.scrollTo(0, pos === 'top' ? 0 : pos === 'middle'"
            " ? (document.documentElement.scrollHeight - innerHeight) / 2"
            " : document.documentElement.scrollHeight)",
            position,
        )
        page.wait_for_timeout(400)  # scroll handlers (a header turning compact) run
        scroll_y = int(page.evaluate("() => scrollY"))
        box = page.locator(cta.selector).first.bounding_box()
        size = page.viewport_size
        if not box or box["y"] < 0 or box["y"] + box["height"] > size["height"]:
            return None
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        hit = page.evaluate(HIT_JS, [x, y, cta.selector])
        page.evaluate(WATCH_JS, [x, y])
        before = page.url
        page.on("request", lambda request: requests.append(request.url))
        page.on("dialog", lambda dialog: (dialogs.append(dialog.type), dialog.dismiss()))
        context.on("page", on_tab)
        page.mouse.click(x, y)
        _wait_for_an_effect(page, before, requests, dialogs, tabs)
        effects = []
        if page.url != before:
            effects.append("url")
        watched = _read_watch(page) if page.url == before else None
        if watched:
            if watched.get("history"):
                effects.append("history")
            if watched.get("dom"):
                effects.append("dom")
            if watched.get("focus"):
                effects.append("focus")
        if requests:
            effects.append("request")
        if dialogs:
            effects.append("dialog")
        if tabs:
            effects.append("tab")
        return ClickTrial(
            position=position, scroll_y=scroll_y, viewport_width=size["width"],
            hit=hit["hit"], on_target=hit["on_target"], effects=effects,
        )  # fmt: skip
    except PlaywrightError:
        return None
    finally:
        context.remove_listener("page", on_tab)
        for tab in tabs:
            tab.close()
        page.close()


def _wait_for_an_effect(page: Page, before: str, requests, dialogs, tabs) -> None:
    """Up to WATCH_MS, returning as soon as anything happened: a working CTA costs little."""
    for _ in range(WATCH_MS // POLL_MS):
        page.wait_for_timeout(POLL_MS)
        if page.url != before or requests or dialogs or tabs:
            return
        watched = _read_watch(page)
        if watched and (watched.get("dom") or watched.get("focus") or watched.get("history")):
            return


def _read_watch(page: Page) -> dict | None:
    try:
        return page.evaluate(WATCH_READ_JS)
    except PlaywrightError:
        return None


def same_site_path(url: str) -> str:
    return urlsplit(url).path or "/"
