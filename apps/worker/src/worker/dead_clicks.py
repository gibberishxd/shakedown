"""Calls to action that only work in some states of the page (A2, D138).

A sticky header that switches to a "compact" style once the page is scrolled can lay a copy of
its links on top of the real ones, with no link behind the copy. Log in works at the top of the
page and does nothing once it is scrolled. A visitor sees a dead button; a test that only clicks
at the top never does.

The matrix: the start page's primary calls to action (header, navigation and the first screen's
links), each clicked in a fresh page at the top, the middle and the bottom of the page, at each
screen width, with a real mouse click at the CTA's centre. The page is scrolled with the mouse
wheel, as a visitor scrolls (a header that hides while scrolling down reacts to the direction;
`scrollTo` jumps); when the CTA isn't on the screen there (a hide-on-scroll header), it scrolls
back up a little and tries again. After the click, anything counts as "something happened": a
new URL or history entry, a request, a visible change on the page, focus moving, a dialog, a new
tab. A CTA dead at some positions and alive at others is a high finding; one the click reached
and that did nothing at every position is a medium one (D140).

Every other click (D140): the agents watch each click of theirs the same way (`ClickWatch`).
A click that reached its target and did nothing for 2 s is a candidate, kept on its page;
after the run, `recheck_candidates` clicks it again on a fresh load of that page, and only one
that is still dead becomes a finding.

Safety: only plain same-site links are clicked (passive mode allows those), and never one the
deny list refuses (log out when signed in, delete, pay...). The same goes for what lies on top of
a CTA (D152): the mouse is moved there first (some buttons only show under it), then what is
under the pointer is looked at, and it is pressed only when it is the CTA itself or another link
that passes the same rules. Something inert on top means a click there never reaches the CTA:
dead, without a press. Another control there (on top of the CTA or inside it), or anything that
handles clicks itself, gives no verdict. Every click is on a fresh load, so the control found by its
CSS path must also still be the same control (D153, `IDENTITY_JS`): otherwise nothing is pressed.
"""

import time
from collections.abc import Callable, Iterable
from urllib.parse import urlsplit

from playwright.sync_api import BrowserContext, Locator, Page
from playwright.sync_api import Error as PlaywrightError

from worker.agent.observe import CSS_PATH_JS
from worker.agent.policy import deny_reason
from worker.evidence import COVER_PAD_PX, ORANGE, Box, Save, evidence_shot
from worker.report import ClickTrial, DeadClick, PageResult
from worker.safety.actions import ElementInfo
from worker.urls import is_same_site
from worker.verify import NAVIGATION_TIMEOUT_MS, wait_until_quiet

MAX_CTAS = 6
WATCH_MS = 2000  # how long a click has to show an effect
POLL_MS = 100
POSITIONS = ("top", "middle", "bottom")
BOTTOM_SHARE = 0.9  # "near the bottom": this share of the way down
WHEEL_STEP_PX = 200  # one notch-ish of a visitor's wheel
WHEEL_PAUSE_MS = 40
BACK_UP_PX = 300  # scrolled back up when a hide-on-scroll header hid the CTA
SETTLE_SCROLL_MS = 400  # scroll handlers (a header turning compact or hiding) run
HOVER_MS = 100  # what shows only under the pointer shows
MAX_RECHECKS = 10  # agent candidates re-clicked per run

# A link that opens a page, as {name, href, aria_label}; null for one that doesn't ("#", mailto:,
# javascript:) or has no name.
LINK_JS = """(a) => {
  const href = a.getAttribute('href') || '';
  if (!href || href.startsWith('#') || /^(mailto|tel|javascript):/i.test(href)) return null;
  const aria_label = a.getAttribute('aria-label');
  const name = (a.innerText || aria_label || '').trim().replace(/\\s+/g, ' ');
  return name ? { name: name.slice(0, 60), href: a.href, aria_label } : null;
}"""

# D153: what a control is, as one string: its type, its words and labels, where it leads. A CSS path
# only says where it is, and a page can put another control there on the next load. `textContent`
# includes hidden text, so a tooltip shown by :hover changes nothing. With no words at all (an icon
# button), its markup tells it apart.
IDENTITY_JS = """(el) => {
  const labels = ['aria-label', 'title', 'value', 'alt'].map((a) => el.getAttribute(a) || '');
  const words = [el.textContent, ...labels].map((t) => t.trim().replace(/\\s+/g, ' '));
  const leads = el.getAttribute('href') || el.getAttribute('formaction')
    || (el.form && el.form.getAttribute('action')) || '';
  const what = words.some(Boolean) ? words : [el.innerHTML];
  return JSON.stringify([el.localName, el.getAttribute('type') || '', ...what, leads]);
}"""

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
    const link = (/*LINK*/)(a);
    if (!link || !visible(a)) continue;
    const top = a.getBoundingClientRect().top;
    const primary = a.closest(inChrome) || top < window.innerHeight;
    if (!primary) continue;
    found.push({ ...link, selector: cssPath(a), identity: (/*IDENTITY*/)(a),
                 chrome: !!a.closest(inChrome) });
  }
  found.sort((x, y) => (y.chrome ? 1 : 0) - (x.chrome ? 1 : 0));
  return found.slice(0, max);
}"""
CTAS_JS = CTAS_JS.replace("/*CSS_PATH*/", CSS_PATH_JS).replace("/*LINK*/", LINK_JS)
CTAS_JS = CTAS_JS.replace("/*IDENTITY*/", IDENTITY_JS)

# Watches the page for effects of the next click; read back with WATCH_READ_JS, removed with
# UNWATCH_JS. An agent's page is watched once per click: each watch replaces the last one, and
# history's methods are wrapped once per document.
WATCH_JS = """([x, y]) => {
  if (window.__sdWatchOff) window.__sdWatchOff();
  const w = { dom: 0, focus: false, history: false, scroll: false };
  const clicked = document.elementFromPoint(x, y);
  window.__sdWatch = w;
  // What a visitor can read (innerText skips what is hidden): a menu shown by CSS alone (:hover,
  // :focus-within) changes it without changing the DOM.
  window.__sdText = document.body ? document.body.innerText : '';
  window.__sdScroll = [scrollX, scrollY];
  const onScroll = () => { w.scroll = true; };
  document.addEventListener('scroll', onScroll, true);
  const visible = (n) => {
    const el = n.nodeType === 1 ? n : n.parentElement;
    if (!el || !el.getBoundingClientRect) return false;
    const r = el.getBoundingClientRect();
    return r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth;
  };
  const observer = new MutationObserver((records) => {
    for (const r of records) {
      if (r.type === 'attributes' && (r.attributeName === 'style' || r.attributeName === 'class')
          && r.target.matches && r.target.matches(':hover, :active')) continue;  // press styles
      if (visible(r.target)) w.dom++;
    }
  });
  observer.observe(document.documentElement, { subtree: true, childList: true,
                                               characterData: true, attributes: true });
  const was = document.activeElement;
  // Focus landing on what was clicked is no response; focus moving elsewhere (a menu, a
  // dialog, a field) is.
  const onFocus = (e) => {
    const t = e.target;
    if (t !== was && !(clicked && (t === clicked || t.contains(clicked)))) w.focus = true;
  };
  document.addEventListener('focusin', onFocus, true);
  const onHistory = () => { w.history = true; };
  if (!window.__sdHistoryWrapped) {
    for (const name of ['pushState', 'replaceState']) {
      const original = history[name];
      history[name] = function (...args) {
        if (window.__sdOnHistory) window.__sdOnHistory();
        return original.apply(this, args);
      };
    }
    window.__sdHistoryWrapped = true;
  }
  window.__sdOnHistory = onHistory;
  addEventListener('popstate', onHistory);
  addEventListener('hashchange', onHistory);
  window.__sdWatchOff = () => {
    observer.disconnect();
    document.removeEventListener('focusin', onFocus, true);
    document.removeEventListener('scroll', onScroll, true);
    removeEventListener('popstate', onHistory);
    removeEventListener('hashchange', onHistory);
    window.__sdOnHistory = null;
    window.__sdWatchOff = null;
  };
}"""
UNWATCH_JS = "() => { if (window.__sdWatchOff) window.__sdWatchOff(); }"
WATCH_READ_JS = """() => {
  const w = window.__sdWatch;
  if (!w) return null;
  const text = document.body ? document.body.innerText : '';
  const [x, y] = window.__sdScroll || [scrollX, scrollY];
  const scrolled = w.scroll || x !== scrollX || y !== scrollY;
  return { ...w, text: text !== window.__sdText, scroll: scrolled };
}"""

# Where on an element a visitor's click lands (A2 follow-up): the centre of its box; when that
# point is on something else, the centre of each of its own line boxes in turn (a link whose text
# wraps has a box wider than its text, and the box's centre can fall on the words around it). The
# first point on the element wins; when none is, the box's centre and what lies there (something
# covers the element). Used as an expression: `(CLICK_POINT_JS)(el)` gives {x, y, hit, on}.
CLICK_POINT_JS = """(el) => {
  const on = (h) => !!h && (h === el || el.contains(h));
  const r = el.getBoundingClientRect();
  const points = [[r.left + r.width / 2, r.top + r.height / 2]];
  for (const q of el.getClientRects()) {
    if (q.width >= 1 && q.height >= 1) points.push([q.left + q.width / 2, q.top + q.height / 2]);
  }
  for (const [x, y] of points) {
    const hit = document.elementFromPoint(x, y);
    if (on(hit)) return { x, y, hit, on: true };
  }
  const [x, y] = points[0];
  return { x, y, hit: document.elementFromPoint(x, y), on: false };
}"""

# Where a visitor would click an element, if they can see it: CLICK_POINT_JS's point, when its box
# is fully on the screen and neither it nor anything around it is hidden or faded out (a header
# slid or faded away while scrolling). Then what lies at that point, and whether it is the element.
POINT_JS = """(el) => {
  const cssPath = /*CSS_PATH*/;
  const r = el.getBoundingClientRect();
  if (r.width < 1 || r.height < 1 || r.top < 0 || r.left < 0
      || r.bottom > innerHeight || r.right > innerWidth) return null;
  for (let n = el; n && n.nodeType === 1; n = n.parentElement) {
    const s = getComputedStyle(n);
    const faded = parseFloat(s.opacity) < 0.1;
    if (s.visibility === 'hidden' || s.display === 'none' || faded) return null;
  }
  const { x, y, hit, on } = (/*CLICK_POINT*/)(el);
  const words = hit ? (hit.innerText || hit.textContent || '') : '';
  const text = words.trim().replace(/\\s+/g, ' ').slice(0, 40);
  const disabled = el.matches(':disabled') || !!el.closest('[aria-disabled="true"], [inert]');
  const hr = hit ? hit.getBoundingClientRect() : null;
  // Another control that takes the click: on top of the element (B2: a replay never clicks one in
  // its place), or inside it (D152: a card's link with a "Quick add" button in it). A frame
  // counts: what is inside it can't be seen from here (a cookie banner's "Accept").
  const control = 'a[href], button, input, select, textarea, label, summary, iframe, object, '
    + 'embed, [role=button], [role=link], [role=menuitem], [role=tab], [onclick]';
  const nearest = hit ? hit.closest(control) : null;
  const other = nearest && nearest !== el && (!on || el.contains(nearest)) ? nearest : null;
  // D152: or something that isn't a control but handles clicks itself: the elements from what was
  // hit up to the element (or up to what they share). NOTE_HANDLERS_JS notes the listeners; React
  // keeps its own on the props; a web component on top can't be seen into.
  const handles = (n) => !!n.onclick || !!(window.__sdHandlers && window.__sdHandlers.has(n))
    || Object.keys(n).some((k) => k.startsWith('__reactProps$') && n[k] && n[k].onClick);
  const closed = (n) => !on && (!!n.shadowRoot || n.localName.includes('-'));
  let acts = false;
  for (let n = hit; n && !n.contains(el); n = n.parentElement) acts ||= handles(n) || closed(n);
  return { x, y, selector: cssPath(el), identity: (/*IDENTITY*/)(el), disabled,
           box: { x: r.left, y: r.top, width: r.width, height: r.height },
           hit_box: hr ? { x: hr.left, y: hr.top, width: hr.width, height: hr.height } : null,
           hit_control: !!other,
           hit_link: other && other.matches('a[href]') ? (/*LINK*/)(other) : null,
           hit_acts: acts,
           hit: hit ? `${hit.tagName.toLowerCase()} '${text}' (${cssPath(hit)})` : '(nothing)',
           on_target: on };
}"""
POINT_JS = POINT_JS.replace("/*CSS_PATH*/", CSS_PATH_JS).replace("/*CLICK_POINT*/", CLICK_POINT_JS)
POINT_JS = POINT_JS.replace("/*LINK*/", LINK_JS).replace("/*IDENTITY*/", IDENTITY_JS)

# Runs before the page's own scripts, in the matrix's pages only: notes which elements listen for
# clicks (the browser doesn't tell a page), so what lies on a link can be judged unpressed (D152).
NOTE_HANDLERS_JS = """(() => {
  const handlers = new WeakSet();
  const add = EventTarget.prototype.addEventListener;
  EventTarget.prototype.addEventListener = function (type, ...rest) {
    if (/^(click|(mouse|pointer)(down|up))$/.test(type) && this instanceof Element)
      handlers.add(this);
    return add.call(this, type, ...rest);
  };
  window.__sdHandlers = handlers;
})()"""


def primary_ctas(page: Page, max_ctas: int = MAX_CTAS, signed_in: bool = False) -> list[DeadClick]:
    """The page's primary calls to action: same-site links in the header and navigation first,
    then the first screen's. Ones the deny list refuses are left out."""
    try:
        found = page.evaluate(CTAS_JS, max_ctas * 3)
    except PlaywrightError:
        return []
    ctas = []
    for item in found:
        if not may_follow(item, page.url, signed_in):
            continue
        ctas.append(
            DeadClick(
                name=item["name"],
                selector=item["selector"],
                identity=item["identity"],
                href=item["href"],
            )
        )
        if len(ctas) >= max_ctas:
            break
    return ctas


def may_follow(link: dict, page_url: str, signed_in: bool) -> bool:
    """May the matrix press this link (LINK_JS)? A same-site one the deny list doesn't refuse."""
    info = ElementInfo(
        role="link", name=link["name"], tag="a", href=link["href"], aria_label=link["aria_label"]
    )
    denied = deny_reason(info, is_demo_target=False, signed_in=signed_in)
    return is_same_site(link["href"], page_url) and denied is None


def cta_matrix(
    context: BrowserContext,
    url: str,
    viewports: list[dict],
    signed_in: bool = False,
    save: Save | None = None,
) -> list[DeadClick]:
    """Click each primary CTA of `url` at the top, middle and near the bottom of the page, at
    each viewport, in a fresh page each time, and record what happened. `save(image, label)`
    keeps a picture of each click that did nothing (B1)."""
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
                trial = _click_once(
                    context,
                    url,
                    viewport,
                    cta,
                    position,
                    save=save,
                    follow=lambda link: may_follow(link, url, signed_in),
                )
                if trial is not None:
                    entry.trials.append(trial)
    return list(results.values())


def _click_once(
    context: BrowserContext,
    url: str,
    viewport: dict,
    control: DeadClick,
    position: str,
    scroll_to: int | None = None,
    save: Save | None = None,
    follow: Callable[[dict], bool] = lambda link: False,
) -> ClickTrial | None:
    """One click in a fresh page, scrolled to `position` (or to `scroll_to` px) with the wheel;
    None when the element isn't on the screen there, even after scrolling back up a little (a
    header that scrolls away is normal). A click that did nothing is pictured right after it
    (B1): this screen size and scroll position, the element outlined, what lies on top too.

    D152: only the element is pressed, or a link on top of it that `follow` allows. Something
    inert on top is a dead trial with `pressed` False; a control on top of it or in it, None.
    D153: and only while it is still `control`; None when another one is in its place now."""
    page = context.new_page()
    try:
        page.add_init_script(NOTE_HANDLERS_JS)
        page.set_viewport_size(viewport)
        page.goto(url, timeout=NAVIGATION_TIMEOUT_MS)
        wait_until_quiet(page)
        target = scroll_to if scroll_to is not None else _position_y(page, position)
        scroll_like_a_visitor(page, target)
        point = visible_point(page.locator(control.selector).first)
        if point is None and int(page.evaluate("() => scrollY")) > 0:
            # A hide-on-scroll header shows again when the visitor scrolls up a little.
            scroll_like_a_visitor(page, max(int(page.evaluate("() => scrollY")) - BACK_UP_PX, 0))
            point = visible_point(page.locator(control.selector).first)
            position = f"{position}, after scrolling up"
        if point is None:
            return None
        with ClickWatch(page, point["x"], point["y"]) as watch:
            page.mouse.move(point["x"], point["y"])
            page.wait_for_timeout(HOVER_MS)
            # What is there now, with the mouse on it: the last look before the press.
            point = visible_point(page.locator(control.selector).first)
            if point is None or point["identity"] != control.identity:
                return None
            taken = point["hit_control"] or point["hit_acts"]  # by something else that acts
            if point["hit_link"]:
                pressed = follow(point["hit_link"])
            else:
                pressed = point["on_target"] and not taken
            if pressed:
                page.mouse.click(point["x"], point["y"])
                watch.wait()
        if taken and not pressed:
            return None  # what a visitor gets there is unknown: never press it to find out
        effects = watch.effects if pressed else []
        screenshot = None
        if save is not None and not effects:
            shot = evidence_shot(page, point_boxes(point))
            screenshot = save(shot, f"dead-click-{position.split(',')[0]}") if shot else None
        return ClickTrial(
            position=position,
            scroll_y=int(point["scroll_y"]),
            viewport_width=page.viewport_size["width"],
            viewport_height=page.viewport_size["height"],
            hit=point["hit"],
            on_target=point["on_target"],
            pressed=pressed,
            effects=effects,
            screenshot=screenshot,
        )
    except PlaywrightError:
        return None
    finally:
        page.close()


def point_boxes(point: dict) -> list[Box]:
    """The element's box (red) and, when the click landed on something else, that (orange)."""
    boxes = [Box(**point["box"])] if point.get("box") else []
    if not point.get("on_target") and point.get("hit_box"):
        boxes.append(Box(**point["hit_box"], color=ORANGE, pad=COVER_PAD_PX))
    return boxes


def _position_y(page: Page, position: str) -> int:
    """The scroll position of "top", "middle" or "bottom" (near it: BOTTOM_SHARE of the way)."""
    room = page.evaluate("() => document.documentElement.scrollHeight - innerHeight")
    share = {"top": 0.0, "middle": 0.5, "bottom": BOTTOM_SHARE}[position]
    return int(max(room, 0) * share)


def scroll_like_a_visitor(page: Page, y: int) -> None:
    """Scroll the page to `y` with mouse-wheel steps, the way a visitor does (scroll handlers
    see the direction and many small moves), then let the handlers run."""
    size = page.viewport_size or {"width": 800, "height": 600}
    page.mouse.move(size["width"] / 2, size["height"] / 2)
    stuck = 0
    for _ in range(200):
        now = int(page.evaluate("() => scrollY"))
        gap = y - now
        if abs(gap) < 2 or stuck >= 3:
            break
        page.mouse.wheel(0, max(min(gap, WHEEL_STEP_PX), -WHEEL_STEP_PX))
        page.wait_for_timeout(WHEEL_PAUSE_MS)
        stuck = stuck + 1 if int(page.evaluate("() => scrollY")) == now else 0
    page.wait_for_timeout(SETTLE_SCROLL_MS)


def visible_point(locator: Locator) -> dict | None:
    """Where a visitor would click the element (its centre, fully on the screen and not hidden
    or faded), what lies there, and the page's scroll position; None if they can't see it."""
    try:
        point = locator.evaluate(POINT_JS)
        if point is not None:
            point["scroll_y"] = locator.page.evaluate("() => scrollY")
        return point
    except PlaywrightError:
        return None


class ClickWatch:
    """Watches a page for any effect of the click made inside the `with` block: a new URL or
    history entry, a request, a visible change (in the DOM or in the text a visitor can read),
    the page or a box scrolling, focus moving away from what was clicked, a dialog (dismissed),
    a new tab (closed), a download (cancelled). `effects` lists what happened."""

    def __init__(self, page: Page, x: float, y: float):
        self.page, self.x, self.y = page, x, y
        self.requests: list[str] = []
        self.dialogs: list[str] = []
        self.tabs: list[Page] = []
        self.downloads = 0
        self.effects: list[str] = []
        self._before = page.url
        self._started = 0.0

    def __enter__(self) -> "ClickWatch":
        self._before = self.page.url
        self.page.evaluate(WATCH_JS, [self.x, self.y])
        self.page.on("request", self._on_request)
        self.page.on("dialog", self._on_dialog)
        self.page.on("download", self._on_download)
        self.page.context.on("page", self._on_tab)
        self._started = time.monotonic()
        return self

    def __exit__(self, *exc) -> None:
        self.effects = self._read()
        try:
            self.page.evaluate(UNWATCH_JS)
        except PlaywrightError:
            pass  # the click navigated: the watch went with the old document
        self.page.remove_listener("request", self._on_request)
        self.page.remove_listener("dialog", self._on_dialog)
        self.page.remove_listener("download", self._on_download)
        self.page.context.remove_listener("page", self._on_tab)
        for tab in self.tabs:
            try:
                tab.close()
            except PlaywrightError:
                pass

    def wait(self) -> None:
        """Until WATCH_MS after the watch started, returning as soon as anything happened."""
        while (time.monotonic() - self._started) * 1000 < WATCH_MS:
            if self._read():
                return
            self.page.wait_for_timeout(POLL_MS)

    def _read(self) -> list[str]:
        effects = []
        if self.page.url != self._before:
            effects.append("url")
        watched = _read_watch(self.page) if self.page.url == self._before else None
        for name in ("history", "dom", "text", "scroll", "focus"):
            if watched and watched.get(name):
                effects.append(name)
        if self.requests:
            effects.append("request")
        if self.dialogs:
            effects.append("dialog")
        if self.tabs:
            effects.append("tab")
        if self.downloads:
            effects.append("download")
        return effects

    def _on_request(self, request) -> None:
        self.requests.append(request.url)

    def _on_dialog(self, dialog) -> None:
        self.dialogs.append(dialog.type)
        try:
            dialog.dismiss()
        except PlaywrightError:
            pass

    def _on_download(self, download) -> None:
        self.downloads += 1
        try:
            download.cancel()
        except PlaywrightError:
            pass

    def _on_tab(self, tab: Page) -> None:
        self.tabs.append(tab)


def _read_watch(page: Page) -> dict | None:
    try:
        return page.evaluate(WATCH_READ_JS)
    except PlaywrightError:
        return None


# --- the agents' clicks (D140) -----------------------------------------------------------------

NOTHING_HAPPENED = (
    f"Nothing happened within {WATCH_MS // 1000} s of the click: no new page or history entry, "
    "no request, no visible change, no scrolling, no focus move, no dialog, tab or download"
)


WATCHED_ROLES = frozenset({"link", "button", "menuitem", "tab"})
# Inputs that look like buttons but change only their own state (no DOM change to see).
UNWATCHED_INPUTS = frozenset({"checkbox", "radio", "file", "color", "range"})


def watched(role: str, input_type: str | None = None) -> bool:
    """Is a click on this a click whose effect we can see? Links and buttons: yes. A checkbox,
    a text field or a plain <div> change nothing visible when they work, so no."""
    return role in WATCHED_ROLES and (input_type or "").lower() not in UNWATCHED_INPUTS


class AgentClickWatch:
    """One click of an agent's, watched like the matrix's (D140): the click goes inside the
    `with` block, then `wait()`. When the element was on the screen, nothing lay on top of it
    and nothing happened, `candidate` is a DeadClick to re-click after the run; otherwise None.
    Elements that aren't links or buttons, are disabled, or are off the screen (Playwright
    scrolls to them, so the point is unknown) aren't watched."""

    def __init__(self, page: Page, locator: Locator, name: str, href: str | None, role: str,
                 input_type: str | None = None):  # fmt: skip
        self.page, self.locator = page, locator
        self.name, self.href = name, href
        self.on = watched(role, input_type)
        self.candidate: DeadClick | None = None
        self._watch: ClickWatch | None = None
        self._point: dict | None = None

    def __enter__(self) -> "AgentClickWatch":
        if not self.on:
            return self
        point = visible_point(self.locator.first)
        if point is None or not point["on_target"] or point.get("disabled"):
            return self
        self._point = point
        try:
            self._watch = ClickWatch(self.page, point["x"], point["y"]).__enter__()
        except PlaywrightError:
            self._watch = None
        return self

    def wait(self) -> None:
        if self._watch is not None:
            self._watch.wait()

    def __exit__(self, kind, *exc) -> None:
        if self._watch is None:
            return
        self._watch.__exit__(kind, *exc)
        if kind is None and not self._watch.effects:
            self.candidate = candidate(self.name, self.href, self._point, self.page)


def candidate(name: str, href: str | None, point: dict, page: Page) -> DeadClick:
    """A click of the agent's that reached its target and did nothing: re-clicked after the
    run (`recheck_candidates`)."""
    size = page.viewport_size or {"width": 0, "height": 0}
    trial = ClickTrial(
        position="agent",
        scroll_y=int(point["scroll_y"]),
        viewport_width=size["width"],
        viewport_height=size["height"],
        hit=point["hit"],
        on_target=True,
    )
    return DeadClick(
        name=name[:60] or "(unnamed)",
        selector=point["selector"],
        identity=point["identity"],
        href=href,
        source="agent",
        trials=[trial],
    )


def keep_candidate(page: PageResult, click: DeadClick) -> None:
    """File a candidate on its page, once per element (an agent may click a dead button
    again and again)."""
    if not any(c.selector == click.selector for c in page.dead_clicks):
        page.dead_clicks.append(click)


def recheck_candidates(
    context: BrowserContext, pages: Iterable[PageResult], save: Save | None = None
) -> int:
    """Click each agent candidate again on a fresh load of its page, at the same size and
    scroll position, with a real mouse click. One still dead is kept (a finding, see
    findings._dead_everywhere); one that works now, or isn't on a fresh page, is dropped, and so
    is one whose place another control has taken (D153: that one isn't pressed).
    Returns how many were re-clicked."""
    done = 0
    for page in pages:
        kept = []
        for click in page.dead_clicks:
            if click.source != "agent" or click.rechecked:
                kept.append(click)
                continue
            if done >= MAX_RECHECKS:
                continue
            done += 1
            first = click.trials[0]
            size = {"width": first.viewport_width, "height": first.viewport_height or 800}
            trial = _click_once(
                context,
                page.url,
                size,
                click,
                "recheck",
                scroll_to=first.scroll_y,
                save=save,
            )
            if trial is not None and trial.on_target and not trial.effects:
                click.trials.append(trial)
                click.rechecked = True
                kept.append(click)
        page.dead_clicks = kept
    return done


def same_site_path(url: str) -> str:
    return urlsplit(url).path or "/"
