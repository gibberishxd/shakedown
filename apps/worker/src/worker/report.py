"""The checker's output format.

These Pydantic models are the contract between the worker (which writes report.json) and the
web app (which reads it later). Pydantic checks types at runtime and handles JSON conversion.
Bump `schema_version` whenever a field changes in a way that would break an existing reader.
"""

from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field


class ConsoleError(BaseModel):
    """A console.error() call ("console"), an uncaught JavaScript exception ("pageerror"), or a
    console.warn() call ("warning", kept apart in PageResult.console_warnings)."""

    kind: Literal["console", "pageerror", "warning"]
    text: str
    location: str | None = None  # "file.js:12:5" when the browser provides it


class FailedRequest(BaseModel):
    """A request that failed at the network level, or got an HTTP 4xx/5xx response."""

    url: str
    method: str
    resource_type: str  # document, script, image, fetch, ...
    status: int | None = None  # None: no response at all (network failure)
    failure: str | None = None  # e.g. "net::ERR_CONNECTION_REFUSED"


class ApiCall(BaseModel):
    """A same-site fetch, xhr or document request the page made, and what its response showed
    (run 10, passive API checks: worker/api_watch.py). The body itself is never kept."""

    url: str
    method: str
    resource_type: str
    status: int | None = None
    duration_ms: int | None = None  # request start to response end
    content_type: str | None = None
    problems: list[dict] = Field(default_factory=list)  # {"kind", "detail"[, "count"]}
    excerpt: str | None = None  # a JSON body's scalar fields, short and redacted (for the model)
    # A3 (D146): bytes on the wire, a short hash of the body (same answer?), and the JSON
    # answer's internal-looking field names ("rates[].internal_margin"), never their values
    transfer_bytes: int | None = None
    body_hash: str | None = None
    internal_fields: list[str] = Field(default_factory=list)


class A11yViolation(BaseModel):
    """One axe-core rule that failed on a page."""

    rule_id: str  # e.g. "color-contrast"
    impact: Literal["minor", "moderate", "serious", "critical"] | None
    help: str
    help_url: str
    targets: list[str]  # CSS selectors of the offending elements


class LayoutCheck(BaseModel):
    """The layout check's measurements of one page at the run's screen size (layout.py)."""

    viewport_width: int
    overflow_px: int = 0  # how much wider than the screen the page is (0: it fits)
    sticking_out: list[dict] = Field(default_factory=list)  # {selector, tag, right, width}
    small_targets: list[dict] = Field(default_factory=list)  # {selector, tag, name, width, height}
    small_target_count: int = 0
    small_text: list[dict] = Field(default_factory=list)  # {selector, text, font_size}
    small_text_count: int = 0

    def problems(self) -> list[str]:
        """Which problems the page has: "overflow", "small-targets", "small-text"."""
        found = []
        if self.overflow_px > 0:
            found.append("overflow")
        if self.small_target_count:
            found.append("small-targets")
        if self.small_text_count:
            found.append("small-text")
        return found


class MetaCheck(BaseModel):
    """The meta/SEO check's result for one page (meta.py)."""

    og_image: str | None = None  # the absolute og:image URL, if the page has one
    problems: list[str] = Field(default_factory=list)  # "og:title missing", ...


class ScrollShift(BaseModel):
    """A1 (D137): a box with overflow: hidden that a field's focus scrolled sideways (or that is
    scrolled sideways now). Measured by worker/scroll_shift.py."""

    container: str  # CSS path of the overflow: hidden box
    shift_px: int  # its scrollLeft after the focus (or now)
    scroll_width: int
    client_width: int
    viewport_width: int
    page_level: bool  # the box is about as wide as the screen: the whole page moves
    field: str | None = None  # the field whose focus scrolled it; None: found already shifted
    stays_after_blur: bool | None = None  # still shifted when the field loses focus
    culprit: dict | None = None  # {selector, past_px}: the child sticking out furthest
    before_screenshot: str | None = None  # storage refs, when the run keeps screenshots
    after_screenshot: str | None = None


class ClickTrial(BaseModel):
    """A2 (D138): one click on a call to action, in a fresh page, at one scroll position."""

    # "top", "middle" or "bottom" (", after scrolling up" when a hide-on-scroll header hid it
    # first); "agent" for an agent's own click, "recheck" for its re-click (D140)
    position: str
    scroll_y: int
    viewport_width: int
    viewport_height: int | None = None
    hit: str  # what is under the pointer at the CTA's centre: "tag 'text' (css path)"
    on_target: bool  # the CTA itself (or something inside it) gets the click
    pressed: bool = True  # D152: False when something inert covers it: nothing was clicked
    # url, history, request, dom, text, scroll, focus, dialog, tab, download
    effects: list[str] = Field(default_factory=list)
    # B1: a click that did nothing, pictured right after it (storage ref), the element outlined
    screenshot: str | None = None


class DeadClick(BaseModel):
    """A2 (D138): a primary call to action and what clicking it did at each scroll position."""

    name: str
    selector: str
    # D153: what the control is (dead_clicks.IDENTITY_JS); without it, it is never pressed again
    identity: str | None = None
    href: str | None = None
    trials: list[ClickTrial] = Field(default_factory=list)
    # D140: "matrix" (the start page's CTAs) or "agent" (a click of the agent's that did
    # nothing: a candidate until `rechecked`, still dead on a fresh load of its page)
    source: Literal["matrix", "agent"] = "matrix"
    rechecked: bool = False

    @property
    def dead_widths(self) -> list[int]:
        """The screen widths at which every click reached it (nothing on top) and none did
        anything (D140)."""
        widths = sorted({t.viewport_width for t in self.trials})
        return [
            w
            for w in widths
            if all(t.on_target and not t.effects for t in self.trials if t.viewport_width == w)
        ]

    @property
    def state_dependent(self) -> bool:
        """Dead at some position and alive at another, at the same screen width."""
        widths = {t.viewport_width for t in self.trials}
        for width in widths:
            here = [t for t in self.trials if t.viewport_width == width]
            if any(t.effects for t in here) and any(not t.effects for t in here):
                return True
        return False


class PageText(BaseModel):
    """A6 (D148): what a page says, for comparing it with its translation (localisation.py)."""

    lang: str | None = None  # <html lang>
    title: str | None = None
    description: str | None = None
    texts: list[str] = Field(default_factory=list)  # short visible texts, each once
    truncated: list[dict] = Field(default_factory=list)  # {selector, text, tag}: cut off
    toasts: list[str] = Field(default_factory=list)  # alerts, status messages, toasts


class PolledEndpoint(BaseModel):
    """A3 (D146): a GET the start page repeated on a timer while nobody touched it."""

    endpoint: str  # "GET /api/rates" (query names only)
    url: str  # the first one seen
    count: int  # how many times in the watch
    interval_s: float  # the median gap between two
    body_bytes: int  # the median size on the wire
    watched_s: int  # how long the page was watched

    @property
    def bytes_per_hour(self) -> int:
        return int(self.body_bytes * 3600 / self.interval_s) if self.interval_s else 0


class DuplicateRequest(BaseModel):
    """A3 (D146): a GET one page visit made several times with the same answer."""

    endpoint: str
    url: str
    count: int


class StaticProbe(BaseModel):
    """A7 (D145): how the start page's HTML is cached and how missing files next to its own
    scripts and stylesheets are answered."""

    page_url: str
    cache_control: str | None = None  # the HTML page's Cache-Control header, None if absent
    hashed_bundle: str | None = None  # one of its scripts named by content hash, if any
    probes: list[dict] = Field(default_factory=list)  # {url, status, content_type}

    @property
    def html_fallbacks(self) -> list[dict]:
        """The missing files answered with 200 and an HTML page."""
        return [
            p for p in self.probes if p.get("status") == 200 and "text/html" in p["content_type"]
        ]


class PageResult(BaseModel):
    """Everything the checker found on one visited page."""

    url: str
    status: int | None  # HTTP status of the page itself; None if navigation failed
    title: str | None = None
    found_on: str | None = None  # the page that linked here; None for the start URL
    screenshot: str | None = None  # path relative to the report folder
    mobile_screenshot: str | None = None  # the same page at 375 px wide
    # B1: elements outlined at the visit, "a11y:<rule>" or "layout:<check>" → storage reference
    evidence_shots: dict[str, str] = Field(default_factory=dict)
    static_probe: StaticProbe | None = None  # A7: the start page only
    polling: list[PolledEndpoint] = Field(default_factory=list)  # A3: the start page only
    # A4 (D147): links in the header, navigation and footer {area, label, href, brand}, and the
    # page's main heading (what a link to it should be called)
    nav_links: list[dict] = Field(default_factory=list)
    heading: str | None = None
    page_text: PageText | None = None  # A6: crawl visits, at the run's width
    # A9 (D150): elements that stop the page scrolling under the wheel (run's width), and
    # controls a fixed or sticky element covers at every scroll position (phone width)
    scroll_traps: list[dict] = Field(default_factory=list)
    covered_controls: list[dict] = Field(default_factory=list)
    duplicate_requests: list[DuplicateRequest] = Field(default_factory=list)  # A3: crawl visits
    console_errors: list[ConsoleError] = Field(default_factory=list)
    console_warnings: list[ConsoleError] = Field(default_factory=list)  # each text once
    failed_requests: list[FailedRequest] = Field(default_factory=list)
    api_calls: list[ApiCall] = Field(default_factory=list)  # run 10: same-site API traffic
    a11y_violations: list[A11yViolation] = Field(default_factory=list)
    error: str | None = None  # set when navigation itself failed or timed out
    load_ms: int | None = None  # time until the "load" event
    soft_404: bool = False  # status 200, but the page says "not found" (single-page apps)
    blocked_requests: list[str] = Field(default_factory=list)  # refused by the safety guard
    # A5: "METHOD url" of each send read-only mode kept from the site (ours, not the site's)
    read_only_blocked: list[str] = Field(default_factory=list)
    layout: LayoutCheck | None = None  # measured at the run's screen size
    scroll_shifts: list[ScrollShift] = Field(default_factory=list)  # A1, at every width probed
    # A2: the start page's CTAs, and (D140) the agents' clicks that did nothing
    dead_clicks: list[DeadClick] = Field(default_factory=list)
    meta: MetaCheck | None = None  # Open Graph, twitter:card, canonical, icons


class BrokenLink(BaseModel):
    """A same-origin link whose target returned 4xx/5xx or could not be loaded."""

    url: str
    status: int | None
    found_on: list[str]  # every page that links to it


class BugReport(BaseModel):
    """One bug, as stored in the `bugs` table and shown on the report page.

    The web app has a TypeScript copy of this shape; tests fail if the two drift apart.
    """

    title: str
    severity: Literal["critical", "high", "medium", "low"]
    category: str  # console-error, network, broken-link, accessibility, performance, visual, ...
    page_url: str
    expected: str | None = None
    actual: str | None = None
    repro_steps: list[str] = Field(default_factory=list)
    evidence: dict = Field(default_factory=dict)  # console errors, failed requests, axe results
    reasoning: str | None = None  # why the agent thinks it's a bug (agent findings)
    screenshot: str | None = None  # storage reference
    step_indexes: list[int] = Field(default_factory=list)  # steps that led here (for replay)
    source: Literal["deterministic", "agent"]
    status: Literal["candidate", "confirmed", "dismissed", "unverified"] = "candidate"
    dismiss_reason: str | None = None


class Report(BaseModel):
    """The full result of one checker run."""

    schema_version: Literal[1] = 1
    target: str
    started_at: datetime
    finished_at: datetime
    pages: list[PageResult] = Field(default_factory=list)
    broken_links: list[BrokenLink] = Field(default_factory=list)
    bugs: list[BugReport] = Field(default_factory=list)


def write_report(report: Report, path: Path) -> None:
    """Save the report as pretty-printed JSON, creating parent folders if needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(report.model_dump_json(indent=2), encoding="utf-8")


def load_report(path: Path) -> Report:
    """Read a report back, validating it against the models."""
    return Report.model_validate_json(path.read_text(encoding="utf-8"))
