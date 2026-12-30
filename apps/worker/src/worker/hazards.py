"""Interaction hazards on phones and desktops (A9, D150).

Scroll traps: an embedded map, canvas or frame that takes the mouse wheel (to zoom) and stops the
page from scrolling while the pointer is over it. At the run's width, each candidate (up to
MAX_TRAP_CANDIDATES) is put in the middle of the screen and the wheel turned over it, as a
visitor scrolling down the page would; if neither the page nor the element itself scrolled while
there was room to scroll, it's a trap.

Covered controls: at phone width, fixed and sticky elements (a chat button, a cookie bar) can sit
on a link or button. The page is sampled at several scroll positions; a control that was on the
screen at some position but had a fixed or sticky element over its centre at every one of them
can't be tapped at all. A sticky header doesn't count: content passes under it while scrolling
and is clear lower on the screen.
"""

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page

MAX_TRAP_CANDIDATES = 3
WHEEL_PX = 240
WHEEL_TURNS = 3
MAX_POSITIONS = 15  # scroll positions sampled for covered controls
SETTLE_MS = 150

# Elements that may take the wheel: frames, canvases and things called a map, big enough to be
# under the pointer while scrolling, and not the whole screen (a full-screen map app is meant).
TRAP_CANDIDATES_JS = """(max) => {
  const cssPath = /*CSS_PATH*/;
  if (document.documentElement.scrollHeight <= innerHeight * 1.2) return [];
  const found = [];
  const sel = 'iframe, canvas, [class*=map i], [id*=map i], [aria-label*=map i]';
  for (const el of document.querySelectorAll(sel)) {
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    if (r.width < 160 || r.height < 120 || r.height > innerHeight * 0.8) continue;
    if (s.visibility === 'hidden' || s.display === 'none') continue;
    if (found.some((f) => f.el.contains(el) || el.contains(f.el))) continue;
    found.push({ el, selector: cssPath(el), tag: el.tagName.toLowerCase(),
                 label: (el.getAttribute('aria-label') || el.getAttribute('title') || '')
                   .slice(0, 60) });
    if (found.length >= max) break;
  }
  return found.map(({ el, ...rest }) => rest);
}"""

# Puts the element in the middle of the screen; its centre, its own scroll, the page's room left.
CENTRE_JS = """(sel) => {
  const el = document.querySelector(sel);
  if (!el) return null;
  const r = el.getBoundingClientRect();
  window.scrollTo(0, Math.max(0, scrollY + r.top - (innerHeight - r.height) / 2));
  const q = el.getBoundingClientRect();
  return { x: q.left + q.width / 2, y: q.top + q.height / 2, scroll_y: scrollY,
           inner: el.scrollTop + el.scrollLeft,
           room: document.documentElement.scrollHeight - innerHeight - scrollY };
}"""
INNER_JS = (
    "(sel) => { const el = document.querySelector(sel); "
    "return el ? el.scrollTop + el.scrollLeft : 0; }"
)

# The controls on screen now, and whether a fixed or sticky element lies over each one's centre.
COVERED_NOW_JS = """() => {
  const cssPath = /*CSS_PATH*/;
  const floating = (el) => {
    for (let n = el; n && n.nodeType === 1; n = n.parentElement) {
      const p = getComputedStyle(n).position;
      if (p === 'fixed' || p === 'sticky') return n;
    }
    return null;
  };
  const out = [];
  const sel = 'a[href], button, [role=button], input[type=submit], input[type=button]';
  for (const el of document.querySelectorAll(sel)) {
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1 || r.top < 0 || r.bottom > innerHeight || r.left < 0
        || r.right > innerWidth) continue;
    if (floating(el)) continue;  // a control inside the floating layer itself
    const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    if (!hit) continue;
    const cover = hit === el || el.contains(hit) ? null : floating(hit);
    const name = (el.innerText || el.getAttribute('aria-label') || el.value || '').trim();
    out.push({ selector: cssPath(el), name: name.replace(/\\s+/g, ' ').slice(0, 60),
               cover: cover ? { selector: cssPath(cover),
                                name: (cover.getAttribute('aria-label') || cover.innerText || '')
                                  .trim().slice(0, 40) } : null,
               box: { x: r.left, y: r.top, width: r.width, height: r.height },
               cover_box: cover ? (() => { const c = cover.getBoundingClientRect();
                 return { x: c.left, y: c.top, width: c.width, height: c.height }; })() : null });
  }
  return out;
}"""


def _js(source: str) -> str:
    from worker.agent.observe import CSS_PATH_JS

    return source.replace("/*CSS_PATH*/", CSS_PATH_JS)


def probe_scroll_traps(page: Page) -> list[dict]:
    """Elements over which the wheel doesn't scroll the page (nor the element)."""
    traps = []
    try:
        candidates = page.evaluate(_js(TRAP_CANDIDATES_JS), MAX_TRAP_CANDIDATES)
        for found in candidates:
            at = page.evaluate(CENTRE_JS, found["selector"])
            if not at or at["room"] < WHEEL_PX:
                continue
            page.wait_for_timeout(SETTLE_MS)
            page.mouse.move(at["x"], at["y"])
            for _ in range(WHEEL_TURNS):
                page.mouse.wheel(0, WHEEL_PX)
                page.wait_for_timeout(60)
            page.wait_for_timeout(300)
            moved = int(page.evaluate("() => scrollY")) - int(at["scroll_y"])
            inner = page.evaluate(INNER_JS, found["selector"]) - at["inner"]
            if abs(moved) < 2 and abs(inner) < 2:
                trap = {"scroll_y": int(at["scroll_y"]), "wheel_px": WHEEL_PX * WHEEL_TURNS}
                traps.append({**found, **trap, "viewport_width": page.viewport_size["width"]})
        page.evaluate("() => window.scrollTo(0, 0)")
        page.mouse.move(0, 0)
    except PlaywrightError:
        return traps
    return traps


def probe_covered_controls(page: Page, save=None) -> list[dict]:
    """Controls that are on the screen at some scroll position and covered by a fixed or sticky
    element at every one. `save(png, label)` keeps a picture of the last position (B1)."""
    from worker.evidence import COVER_PAD_PX, ORANGE, Box, evidence_shot

    seen: dict[str, dict] = {}
    try:
        height = page.evaluate("() => document.documentElement.scrollHeight - innerHeight")
        steps = min(MAX_POSITIONS, max(2, int(height / (page.viewport_size["height"] * 0.5)) + 1))
        # every half screen, always the top and the very end (a page a little taller than the
        # screen is clear only at its end)
        positions = sorted({int(height * i / (steps - 1)) for i in range(steps)} | {0, height})
        for y in positions:
            page.evaluate("(y) => window.scrollTo(0, y)", y)
            page.wait_for_timeout(SETTLE_MS)
            actual = int(page.evaluate("() => scrollY"))
            for control in page.evaluate(_js(COVERED_NOW_JS)):
                entry = seen.setdefault(control["selector"], {**control, "clear": False, "at": []})
                if control["cover"] is None:
                    entry["clear"] = True
                else:
                    entry["at"].append(actual)
                    entry.update(cover=control["cover"], box=control["box"],
                                 cover_box=control["cover_box"])  # fmt: skip
        covered = [e for e in seen.values() if not e["clear"] and e["at"]]
        for entry in covered:
            if save is not None:
                page.evaluate("(y) => window.scrollTo(0, y)", entry["at"][-1])
                page.wait_for_timeout(SETTLE_MS)
                boxes = [
                    Box(**entry["box"]),
                    Box(**entry["cover_box"], color=ORANGE, pad=COVER_PAD_PX),
                ]
                shot = evidence_shot(page, boxes)
                entry["screenshot"] = save(shot, "covered") if shot else None
        page.evaluate("() => window.scrollTo(0, 0)")
    except PlaywrightError:
        return []
    width = page.viewport_size["width"]
    return [
        {"selector": e["selector"], "name": e["name"], "cover": e["cover"], "scroll_ys": e["at"],
         "viewport_width": width, "screenshot": e.get("screenshot")}
        for e in covered
    ]  # fmt: skip
