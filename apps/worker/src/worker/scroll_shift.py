"""Content that shifts sideways inside an `overflow: hidden` box (A1, D137).

A box with `overflow: hidden` whose content is wider than the box (a slider's next slides, a
decorative glow, a row that can't shrink) can still be scrolled by the browser: focusing a field
that sticks out past its right edge scrolls the box to show the field. The visitor has no
scrollbar to scroll it back, so the page or card stays cut off on the left until a reload.

Two measurements, both in one page.evaluate:
- `probe_scroll_shift`: for every hidden-overflow box that is wider inside than outside and holds
  a field, focus each field (focus only, nothing is typed), see which boxes scrolled sideways,
  then put everything back. Safe on any page: it focuses, it never types or submits.
- `current_shifts`: hidden-overflow boxes that are scrolled sideways right now (after an agent's
  typing, for example), without touching the page.

The fix is the same in every case: `overflow-x: clip` (it clips without making a scroll box), or
keep the child inside its box.
"""

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page

from worker.agent.observe import CSS_PATH_JS
from worker.report import ScrollShift

MAX_ELEMENTS = 5000  # elements scanned per page
MAX_FIELDS = 20  # fields focused per page
MIN_SHIFT_PX = 2  # a 1 px difference is rounding
# Fields a visitor types into (a focus on one of them is what scrolls the box).
FIELD_SELECTOR = ", ".join(
    [
        "input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=button])"
        ":not([type=submit]):not([type=reset]):not([disabled])",
        "textarea:not([disabled])",
        "select:not([disabled])",
        '[contenteditable=""]',
        "[contenteditable=true]",
    ]
)
PAGE_LEVEL = 0.9  # a box this share of the screen wide (and half the page tall) is "the page"
FIX = (
    "Use overflow-x: clip instead of overflow: hidden on this box (clip doesn't create a scroll "
    "container), or keep the child that sticks out inside it."
)


SHIFT_JS = """(opts) => {
  const cssPath = /*CSS_PATH*/;
  const hidden = (el) => {
    const s = getComputedStyle(el);
    return s.overflowX === 'hidden';  // 'clip' makes no scroll box, so it can't shift
  };
  const visible = (el) => !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
  const boxes = [];
  const all = [document.documentElement, ...document.querySelectorAll('body, body *')];
  for (const el of all.slice(0, opts.maxElements)) {
    if (hidden(el) && el.scrollWidth - el.clientWidth > 1) boxes.push(el);
  }
  const culpritOf = (box) => {
    const edge = box.getBoundingClientRect().right;
    let best = null;
    for (const child of [...box.querySelectorAll('*')].slice(0, opts.maxElements)) {
      if (!visible(child)) continue;
      const past = child.getBoundingClientRect().right - edge;
      if (past > 1 && (!best || past > best.past_px)) {
        best = { selector: cssPath(child), past_px: Math.round(past) };
      }
    }
    return best;
  };
  const describe = (box, extra) => ({
    container: cssPath(box), shift_px: Math.round(box.scrollLeft),
    scroll_width: box.scrollWidth, client_width: box.clientWidth,
    viewport_width: window.innerWidth,
    // "The page": as wide as the screen and holding at least half of the page's height (a
    // full-width card on a phone is still a card).
    page_level: box.clientWidth >= window.innerWidth * opts.pageLevel &&
      box.getBoundingClientRect().height >= document.body.getBoundingClientRect().height * 0.5,
    ...extra,
  });
  if (!opts.probe) {
    return boxes.filter((b) => Math.abs(b.scrollLeft) >= opts.minShift)
                .map((b) => describe(b, { field: null, culprit: culpritOf(b) }));
  }
  const fieldSel = opts.fieldSelector;
  const fields = [];
  for (const box of boxes) {
    for (const f of box.querySelectorAll(fieldSel)) {
      if (visible(f) && !fields.includes(f)) fields.push(f);
      if (fields.length >= opts.maxFields) break;
    }
  }
  const active = document.activeElement;
  const winX = window.scrollX, winY = window.scrollY;
  const start = new Map(boxes.map((b) => [b, [b.scrollLeft, b.scrollTop]]));
  const restore = () => {
    for (const [b, [left, top]] of start) { b.scrollLeft = left; b.scrollTop = top; }
    window.scrollTo(winX, winY);
  };
  const found = new Map();
  for (const field of fields) {
    const culprits = new Map(boxes.map((b) => [b, culpritOf(b)]));
    field.focus();
    const moved = boxes.filter((b) => Math.abs(b.scrollLeft - start.get(b)[0]) >= opts.minShift);
    field.blur();
    for (const box of moved) {
      const stays = Math.abs(box.scrollLeft - start.get(box)[0]) >= opts.minShift;
      if (!found.has(box)) {
        field.focus();  // measure while shifted, as the visitor sees it
        found.set(box, describe(box, { field: cssPath(field), stays_after_blur: stays,
                                       culprit: culprits.get(box) }));
        field.blur();
      }
    }
    restore();
  }
  if (active && active !== document.body && active.focus) active.focus({ preventScroll: true });
  else if (document.activeElement && document.activeElement.blur) document.activeElement.blur();
  restore();
  return [...found.values()];
}""".replace("/*CSS_PATH*/", CSS_PATH_JS)


def _measure(page: Page, probe: bool) -> list[ScrollShift]:
    options = {
        "probe": probe,
        "maxElements": MAX_ELEMENTS,
        "maxFields": MAX_FIELDS,
        "minShift": MIN_SHIFT_PX,
        "pageLevel": PAGE_LEVEL,
        "fieldSelector": FIELD_SELECTOR,
    }
    try:
        return [ScrollShift(**item) for item in page.evaluate(SHIFT_JS, options)]
    except PlaywrightError:
        return []


def probe_scroll_shift(page: Page) -> list[ScrollShift]:
    """Focus every field inside a hidden-overflow box that is wider inside than outside, and
    report the boxes that scrolled sideways. Types nothing; leaves the page as it found it."""
    return _measure(page, probe=True)


def capture_shift(page: Page, shift: ScrollShift, save) -> None:
    """Before/after screenshots of one shift found by the probe: the screen as it is, then with
    the field focused again (shifted), then put back. `save(png, label)` stores one image."""
    if not shift.field:
        return
    try:
        shift.before_screenshot = save(page.screenshot(), "shift-before")
        page.locator(shift.field).first.focus()
        shift.after_screenshot = save(page.screenshot(), "shift-after")
    except PlaywrightError:
        return
    finally:
        try:
            page.evaluate(
                "(sel) => { document.activeElement && document.activeElement.blur();"
                " const box = document.querySelector(sel); if (box) box.scrollLeft = 0; }",
                shift.container,
            )
        except PlaywrightError:
            pass


def current_shifts(page: Page) -> list[ScrollShift]:
    """Hidden-overflow boxes that are scrolled sideways right now (no probing)."""
    return _measure(page, probe=False)
