"""Turn what the checks saw on each page into bug reports.

Raw results are per page; bugs are per *problem*. The same console error, failing API call or
accessibility rule often shows on several pages (a broken header is on every page), so findings
are grouped by what's wrong, and the evidence lists every page it was seen on.

Deterministic findings come with hard evidence, so they're "confirmed" from the start.
Severity follows the rubric in the product brief (5.4).
"""

import re
from collections import defaultdict
from urllib.parse import urlsplit

from worker.api_watch import endpoint_of
from worker.layout import MIN_FONT_PX, MIN_TARGET_PX
from worker.report import BugReport, ConsoleError, DeadClick, PageResult

WATCH_SECONDS = 2  # how long a click has to show an effect (dead_clicks.WATCH_MS)

SLOW_PAGE_MS = 3000

# Resource types whose failure breaks a feature (data didn't load), vs. a missing asset.
DATA_REQUESTS = {"document", "fetch", "xhr"}

# Run 10, passive API checks (docs/RUN_PLAN_10.md).
SLOW_API_MS = 3000  # the slow-page line; seen on two calls to the same endpoint
VERY_SLOW_API_MS = 10_000  # Nielsen's limit of attention; once is enough
API_CALLS = {"fetch", "xhr"}
CORS_BLOCKED = re.compile(
    r"Access to (?:fetch|XMLHttpRequest) at '([^']+)'(?: \(redirected from '[^']+'\))? "
    r"from origin '([^']+)' has been blocked by CORS policy"
)


def findings_from_pages(pages: list[PageResult], signed_in: bool = False) -> list[BugReport]:
    """Every deterministic finding. `signed_in`: whether the run was signed in, for the API
    checks (a 401 while signed out is the app saying "not logged in", not a bug)."""
    broken = _broken_links(pages)
    broken_urls = {bug.evidence["link"] for bug in broken}
    cors = _cors(pages)
    cors_urls = {url for bug in cors for url in bug.evidence["urls"]}
    bugs = (
        _console_errors(pages)
        + _console_warnings(pages)
        + _failed_requests(pages, skip_urls=broken_urls | cors_urls, signed_in=signed_in)
        + cors
        + _slow_api(pages)
        + _api_bodies(pages, signed_in)
        + broken
        + _accessibility(pages)
        + _slow_pages(pages)
        + _layout(pages)
        + _scroll_shifts(pages)
        + _dead_clicks(pages)
        + _dead_controls(pages)
        + _stale_deploys(pages)
        + _link_targets(pages)
        + _localisation(pages)
        + _scroll_traps(pages)
        + _covered_controls(pages)
        + _polling(pages)
        + _duplicate_requests(pages)
        + ([] if signed_in else _internal_fields(pages))
        + _meta(pages)
    )
    return _with_screenshots(bugs, pages)


def _with_screenshots(bugs: list[BugReport], pages: list[PageResult]) -> list[BugReport]:
    """B1: every finding pictured by the check that found it. A probe's own picture first (a
    dead click right after the click, a shifted box with its field focused); else the element
    outlined at the visit (an accessibility rule's first element, a layout problem's first);
    else the page as that visit saw it. Never a later page view."""
    by_url = {page.url: page for page in pages}
    for bug in bugs:
        page = by_url.get(bug.page_url)
        if bug.screenshot or page is None:
            continue
        key = _evidence_key(bug)
        bug.screenshot = (page.evidence_shots.get(key) if key else None) or page.screenshot
    return bugs


def _evidence_key(bug: BugReport) -> str | None:
    """Which of a visit's element pictures shows this finding (browser.EVIDENCE_KEYS)."""
    check = bug.evidence.get("check")
    if check in ("overflow", "small-targets", "small-text"):
        return f"layout:{check}"
    if bug.evidence.get("a11y"):
        return f"a11y:{bug.evidence['a11y'][0]['rule_id']}"
    return None


def _first_shot(trials) -> str | None:
    """The picture of the first click that did nothing (dead_clicks._click_once)."""
    return next((t.screenshot for t in trials if not t.effects and t.screenshot), None)


def _deterministic(**fields) -> BugReport:
    return BugReport(source="deterministic", status="confirmed", **fields)


def _console_errors(pages: list[PageResult]) -> list[BugReport]:
    groups: dict[tuple[str, str], list[str]] = defaultdict(list)
    for page in pages:
        for error in page.console_errors:
            if CORS_BLOCKED.search(error.text):
                continue  # one CORS finding instead (_cors)
            groups[(error.kind, error.text)].append(page.url)
    bugs = []
    for (kind, text), urls in groups.items():
        uncaught = kind == "pageerror"
        bugs.append(
            _deterministic(
                title=f"{'Uncaught exception' if uncaught else 'Console error'}: {_short(text)}",
                severity="high" if uncaught else "medium",
                category="console-error",
                page_url=urls[0],
                expected="The page runs without JavaScript errors.",
                actual=f"{'Uncaught exception' if uncaught else 'console.error'}: {text}",
                repro_steps=[f"Open {urls[0]}", "Open the browser's developer console"],
                evidence={"console_errors": [{"kind": kind, "text": text}], "pages": _unique(urls)},
            )
        )
    return bugs


def _console_warnings(pages: list[PageResult]) -> list[BugReport]:
    """Console warnings, low. Run 10 (OPEN_QUESTIONS 16): warnings seen on exactly the same pages
    are one finding, so a missing translation logged on every page is one finding listing them
    all, not one per page. The title comes from the warnings, not the pages, so the crawl and a
    later run that see the same warnings name it the same way."""
    seen: dict[str, ConsoleError] = {}
    pages_of: dict[str, list[str]] = defaultdict(list)
    for page in pages:
        for warning in page.console_warnings:
            seen.setdefault(warning.text, warning)
            if page.url not in pages_of[warning.text]:
                pages_of[warning.text].append(page.url)
    groups: dict[tuple[str, ...], list[ConsoleError]] = defaultdict(list)
    for text, warning in seen.items():
        groups[tuple(pages_of[text])].append(warning)
    bugs = []
    for urls, warnings in groups.items():
        first = _short(warnings[0].text, 80)
        title = (
            f"Console warning: {first}"
            if len(warnings) == 1
            else f"Console warnings: {first} (and {len(warnings) - 1} more)"
        )
        listed = "; ".join(_short(w.text, 120) for w in warnings[:10])
        more = f" (and {len(warnings) - 10} more)" if len(warnings) > 10 else ""
        where = _path(urls[0]) if len(urls) == 1 else f"{len(urls)} pages"
        bugs.append(
            _deterministic(
                title=title,
                severity="low",
                category="console-warning",
                page_url=urls[0],
                expected="The page runs without console warnings.",
                actual=f"{len(warnings)} console.warn message(s) on {where}: {listed}{more}",
                repro_steps=[f"Open {urls[0]}", "Open the browser's developer console"],
                evidence={
                    "check": "console-warnings",
                    "console_warnings": [w.model_dump() for w in warnings],
                    "pages": list(urls),
                },
            )
        )
    return bugs


def _failed_requests(
    pages: list[PageResult], skip_urls: set[str], signed_in: bool = False
) -> list[BugReport]:
    groups: dict[tuple[str, int | None, str | None], list] = defaultdict(list)
    for page in pages:
        for request in page.failed_requests:
            if request.url in skip_urls:
                continue  # already reported as a broken link, or as a CORS failure
            if request.status == 401 and request.resource_type in API_CALLS and not signed_in:
                continue  # run 10: "not logged in", the expected answer while signed out
            # Run 10: an API endpoint is one finding whatever its query or ids (holdout bug 1
            # came back once per room); other resources stay per URL (each image is its own).
            where = (
                endpoint_of(request.method, request.url)
                if request.resource_type in API_CALLS
                else f"{request.method} {_path(request.url)}"
            )
            groups[(where, request.status, request.failure)].append((page.url, request))
    bugs = []
    for (where, status, failure), seen in groups.items():
        request = seen[0][1]
        urls = _unique(page_url for page_url, _ in seen)
        requested = _unique(r.url for _, r in seen)
        paths = _unique(urlsplit(url).path for url in requested)
        if len(paths) == 1:  # one path (queries aside): name it, not its folded form
            where = f"{request.method} {paths[0]}"
        problem = f"HTTP {status}" if status else (failure or "request failed")
        breaks_data = request.resource_type in DATA_REQUESTS
        server_error = status is not None and status >= 500
        bugs.append(
            _deterministic(
                title=f"{where} fails with {problem}",
                severity="high" if breaks_data or server_error else "medium",
                category="network",
                page_url=urls[0],
                expected=f"The {request.resource_type} request succeeds.",
                actual=f"{request.method} {request.url} returned {problem}"
                + (f" (and {len(requested) - 1} more like it)." if len(requested) > 1 else "."),
                repro_steps=[
                    f"Open {urls[0]}",
                    "Open the developer tools' Network tab",
                    f"Find {request.url}",
                ],
                evidence={
                    "failed_requests": [request.model_dump()],
                    "urls": requested,
                    "pages": urls,
                },
            )
        )
    return bugs


def _cors(pages: list[PageResult]) -> list[BugReport]:
    """One finding per blocked origin: the console error and the failed request it causes are
    the same problem (they used to come back as two or three findings)."""
    groups: dict[str, dict] = {}
    for page in pages:
        for error in page.console_errors:
            match = CORS_BLOCKED.search(error.text)
            if not match:
                continue
            url, origin = match.group(1), match.group(2)
            parts = urlsplit(url)
            blocked = f"{parts.scheme}://{parts.netloc}"
            group = groups.setdefault(blocked, {"urls": [], "pages": [], "origin": origin})
            group["urls"].append(url)
            group["pages"].append(page.url)
    return [
        _deterministic(
            title=f"Cross-origin request blocked by CORS: {blocked}",
            severity="high",
            category="network",
            page_url=group["pages"][0],
            expected=f"Requests from {group['origin']} to {blocked} are allowed (the server "
            "sends Access-Control-Allow-Origin), or the app doesn't make them.",
            actual=f"The browser blocked {len(_unique(group['urls']))} request(s) to {blocked}: "
            + ", ".join(_unique(group["urls"])[:5]),
            repro_steps=[f"Open {group['pages'][0]}", "Open the browser's developer console"],
            evidence={"urls": _unique(group["urls"]), "pages": _unique(group["pages"])},
        )
        for blocked, group in groups.items()
    ]


def _slow_api(pages: list[PageResult]) -> list[BugReport]:
    """An endpoint (ids folded) that took SLOW_API_MS on two or more calls, or VERY_SLOW_API_MS
    once. Documents are left to the slow-page check."""
    seen: dict[str, list[tuple[int, str]]] = defaultdict(list)
    for page in pages:
        for call in page.api_calls:
            if call.resource_type in API_CALLS and call.duration_ms is not None:
                seen[endpoint_of(call.method, call.url)].append((call.duration_ms, page.url))
    bugs = []
    for endpoint, timings in seen.items():
        slow = [(ms, url) for ms, url in timings if ms >= SLOW_API_MS]
        worst = max((ms for ms, _ in timings), default=0)
        if len(slow) < 2 and worst < VERY_SLOW_API_MS:
            continue
        urls = _unique(url for _, url in slow)
        bugs.append(
            _deterministic(
                title=f"Slow API: {endpoint} takes up to {worst / 1000:.1f} s",
                severity="low",
                category="performance",
                page_url=urls[0],
                expected=f"The app's API answers in under {SLOW_API_MS / 1000:.0f} s.",
                actual=f"{len(slow)} of {len(timings)} call(s) to {endpoint} took "
                f"{SLOW_API_MS / 1000:.0f} s or more (slowest {worst} ms).",
                repro_steps=[f"Open {urls[0]}", "Open the developer tools' Network tab"],
                evidence={
                    "endpoint": endpoint,
                    "durations_ms": sorted(ms for ms, _ in timings),
                    "pages": urls,
                },
            )
        )
    return bugs


def _api_bodies(pages: list[PageResult], signed_in: bool) -> list[BugReport]:
    """Stack traces, raw database errors, secrets and (signed out) other people's email
    addresses in the app's API responses, one finding per problem and endpoint."""
    groups: dict[tuple[str, str], dict] = {}
    for page in pages:
        for call in page.api_calls:
            for problem in call.problems:
                if problem["kind"] == "emails" and signed_in:
                    continue  # an admin's customer list is supposed to show emails
                key = (problem["kind"], endpoint_of(call.method, call.url))
                group = groups.setdefault(key, {"problem": problem, "pages": [], "status": []})
                group["pages"].append(page.url)
                group["status"].append(call.status)
    bugs = []
    for (kind, endpoint), group in groups.items():
        problem, urls = group["problem"], _unique(group["pages"])
        title, severity, expected = API_BODY_FINDINGS[kind]
        bugs.append(
            _deterministic(
                title=title.format(endpoint=endpoint, detail=problem["detail"]),
                severity=severity,
                category="security",
                page_url=urls[0],
                expected=expected,
                actual=f"{endpoint} answered (HTTP {group['status'][0]}) with {problem['detail']}.",
                repro_steps=[
                    f"Open {urls[0]}",
                    "Open the developer tools' Network tab",
                    f"Look at the response of {endpoint}",
                ],
                evidence={"endpoint": endpoint, "problem": problem, "pages": urls},
            )
        )
    return bugs


API_BODY_FINDINGS = {
    "stack-trace": (
        "API response exposes a stack trace: {endpoint}",
        "medium",
        "Errors reach the browser as a short message; stack traces stay in the server's logs "
        "(CWE-209).",
    ),
    "sql-error": (
        "API response exposes a database error: {endpoint}",
        "medium",
        "Database errors stay on the server; the browser gets a short message (CWE-209).",
    ),
    "secret": (
        "API response contains {detail}: {endpoint}",
        "high",
        "Passwords, password hashes and secret keys never leave the server.",
    ),
    "emails": (
        "API response lists {detail} while signed out: {endpoint}",
        "medium",
        "A signed-out visitor doesn't receive other people's email addresses.",
    ),
}


def _broken_links(pages: list[PageResult]) -> list[BugReport]:
    linked_from: dict[str, list[str]] = defaultdict(list)
    for page in pages:
        if page.found_on and (_is_error(page.status) or page.error or page.soft_404):
            linked_from[page.url].append(page.found_on)
    by_url = {page.url: page for page in pages}
    bugs = []
    for url, sources in linked_from.items():
        page = by_url[url]
        if _is_error(page.status):  # a real HTTP error is the stronger evidence
            problem = f"returns HTTP {page.status}"
        elif page.soft_404:
            problem = "shows a 'not found' page"
        else:
            problem = f"can't be loaded ({page.error})"
        bugs.append(
            _deterministic(
                title=f"Broken link: {_path(url)} {problem}",
                severity="low",
                category="broken-link",
                page_url=sources[0],
                expected="Links lead to a working page.",
                actual=f"The link to {url} {problem}.",
                repro_steps=[f"Open {sources[0]}", f"Click the link to {_path(url)}"],
                evidence={"link": url, "status": page.status, "pages": _unique(sources)},
            )
        )
    return bugs


def _accessibility(pages: list[PageResult]) -> list[BugReport]:
    groups: dict[str, list] = defaultdict(list)
    for page in pages:
        for violation in page.a11y_violations:
            groups[violation.rule_id].append((page.url, violation))
    bugs = []
    for rule_id, seen in groups.items():
        violation = seen[0][1]
        urls = _unique(url for url, _ in seen)
        targets = _unique(t for _, v in seen for t in v.targets)
        bugs.append(
            _deterministic(
                title=f"Accessibility: {violation.help}",
                severity="medium",
                category="accessibility",
                page_url=urls[0],
                expected=violation.help + ".",
                actual=f"{len(targets)} element(s) fail rule '{rule_id}': {', '.join(targets[:5])}",
                repro_steps=[
                    f"Open {urls[0]}",
                    f"Run an axe accessibility scan (rule '{rule_id}')",
                ],
                evidence={
                    "a11y": [{**violation.model_dump(), "targets": targets}],
                    "pages": urls,
                },
            )
        )
    return bugs


def _slow_pages(pages: list[PageResult]) -> list[BugReport]:
    return [
        _deterministic(
            title=f"Slow page: {_path(page.url)} took {page.load_ms / 1000:.1f} s to load",
            severity="low",
            category="performance",
            page_url=page.url,
            expected=f"The page loads in under {SLOW_PAGE_MS / 1000:.0f} s.",
            actual=f"The load event fired after {page.load_ms} ms.",
            repro_steps=[f"Open {page.url}"],
            evidence={"load_ms": page.load_ms, "pages": [page.url]},
        )
        for page in pages
        if page.load_ms is not None and page.load_ms > SLOW_PAGE_MS
    ]


def _layout(pages: list[PageResult]) -> list[BugReport]:
    """Layout problems, one finding per problem per page: the elements differ page by page."""
    bugs = []
    for page in pages:
        layout = page.layout
        if layout is None:
            continue
        width, path = layout.viewport_width, _path(page.url)
        common = {
            "category": "layout",
            "page_url": page.url,
            "repro_steps": [f"Open {page.url} in a {width} px wide window"],
        }
        if layout.overflow_px > 0:
            names = ", ".join(e["selector"] for e in layout.sticking_out) or "(not found)"
            bugs.append(
                _deterministic(
                    title=f"Page wider than the screen: {path} scrolls sideways at {width} px",
                    severity="medium",
                    expected=f"The page fits a {width} px wide screen (WCAG 1.4.10 Reflow).",
                    actual=f"The page is {layout.overflow_px} px wider than the screen. "
                    f"Sticking out: {names}",
                    evidence={
                        "check": "overflow",
                        "viewport_width": width,
                        "overflow_px": layout.overflow_px,
                        "elements": layout.sticking_out,
                        "pages": [page.url],
                    },
                    **common,
                )
            )
        if layout.small_target_count:
            listed = ", ".join(
                f'{t["tag"]} "{t["name"]}" ({t["width"]}×{t["height"]})'
                for t in layout.small_targets
            )
            bugs.append(
                _deterministic(
                    title=f"Small tap targets on {path} at {width} px",
                    severity="low",
                    expected=f"Controls are at least {MIN_TARGET_PX}×{MIN_TARGET_PX} px on a "
                    "phone, or have that much room around them (WCAG 2.2 SC 2.5.8, AA).",
                    actual=f"{layout.small_target_count} control(s) are smaller: {listed}",
                    evidence={
                        "check": "small-targets",
                        "viewport_width": width,
                        "count": layout.small_target_count,
                        "elements": layout.small_targets,
                        "pages": [page.url],
                    },
                    **common,
                )
            )
        if layout.small_text_count:
            listed = ", ".join(f'"{t["text"]}" ({t["font_size"]} px)' for t in layout.small_text)
            bugs.append(
                _deterministic(
                    title=f"Small text on {path}",
                    severity="low",
                    expected=f"Text is at least {MIN_FONT_PX} px, outside code.",
                    actual=f"{layout.small_text_count} text element(s) are smaller: {listed}",
                    evidence={
                        "check": "small-text",
                        "viewport_width": width,
                        "count": layout.small_text_count,
                        "elements": layout.small_text,
                        "pages": [page.url],
                    },
                    **common,
                )
            )
    return bugs


PHONE_MAX_PX = 480  # a shift of the whole page at this width or less leaves it unusable


def _scroll_shifts(pages: list[PageResult]) -> list[BugReport]:
    """A1 (D137): one finding per overflow: hidden box that a field's focus scrolled sideways
    (or that an action left scrolled), with every width and page it happened on: a shared
    component (a header, a product's buy box) is one problem, not one per page. High when the
    whole page moves on a phone (the page is unusable until a reload), medium otherwise."""
    from worker.scroll_shift import FIX

    by_box: dict[str, list[tuple[str, object]]] = {}
    for page in pages:
        for shift in page.scroll_shifts:
            by_box.setdefault(shift.container, []).append((page.url, shift))
    bugs = []
    for box, seen in by_box.items():
        shifts = [shift for _, shift in seen]
        urls = list(dict.fromkeys(url for url, _ in seen))
        first, worst = urls[0], max(shifts, key=lambda s: s.shift_px)
        widths = sorted({s.viewport_width for s in shifts})
        on_phone = any(s.page_level and s.viewport_width <= PHONE_MAX_PX for s in shifts)
        stays = any(s.stays_after_blur is not False for s in shifts)
        how = f"focusing {worst.field}" if worst.field else "an earlier action"
        culprit = worst.culprit or {}
        where = (
            f" The child sticking out furthest: {culprit['selector']} "
            f"({culprit['past_px']} px past the right edge)."
            if culprit
            else ""
        )
        more = f" (and {len(urls) - 1} more page(s))" if len(urls) > 1 else ""
        subject = "The page" if worst.page_level else f"Content of {box}"
        bugs.append(
            _deterministic(
                title=f"{subject} shifts {worst.shift_px} px sideways when a field is focused "
                f"on {_path(first)}{more}",
                severity="high" if on_phone else "medium",
                category="layout",
                page_url=first,
                expected="The page stays in place when a field gets focus; nothing moves "
                "sideways or gets cut off.",
                actual=f"At {', '.join(f'{w} px' for w in widths)}, {how} scrolls {box} "
                f"(overflow: hidden) {worst.shift_px} px to the left"
                + (", and it stays shifted: the visitor can't scroll it back." if stays else ".")
                + f" Its content is {worst.scroll_width} px wide in a {worst.client_width} px "
                f"box.{where}",
                repro_steps=[
                    f"Open {first} in a {widths[0]} px wide window",
                    f"Tap or click the field {worst.field}" if worst.field else "Type in a field",
                    "Look at the left edge of the content: it is cut off",
                ],
                evidence={
                    "check": "scroll-shift",
                    "container": box,
                    "field": worst.field,
                    "shift_px": worst.shift_px,
                    "scroll_width": worst.scroll_width,
                    "client_width": worst.client_width,
                    "viewport_widths": widths,
                    "stays_after_blur": stays,
                    "culprit": worst.culprit,
                    "suggested_fix": FIX,
                    "before_screenshot": worst.before_screenshot,
                    "after_screenshot": worst.after_screenshot,
                    "pages": urls,
                },
                screenshot=worst.after_screenshot,
            )
        )
    return bugs


def _dead_clicks(pages: list[PageResult]) -> list[BugReport]:
    """A2 (D138): a primary call to action that works at some scroll positions and does nothing
    at others, at the same screen width. High: a visitor's main way forward is dead."""
    bugs = []
    for page in pages:
        for cta in page.dead_clicks:
            if not cta.state_dependent:
                continue
            alive = [t for t in cta.trials if t.effects]
            dead = [t for t in cta.trials if not t.effects]
            widths = sorted({t.viewport_width for t in dead})
            works = ", ".join(
                f"the {t.position} ({t.viewport_width} px: {'/'.join(t.effects)})" for t in alive
            )
            fails = ", ".join(f"the {t.position} (scrolled to {t.scroll_y} px)" for t in dead)
            covered = [t for t in dead if not t.on_target]
            instead = (
                f" There the click lands on {covered[0].hit}, which lies on top of it, so it "
                "never reaches the link."
                if covered
                else ""
            )
            if any(not t.pressed for t in covered):
                instead += " (What lies on top wasn't pressed: Shakedown only presses the link.)"
            fix = (
                "Something covers the link once the page is scrolled: remove it, make it the "
                "link, or give it pointer-events: none."
                if covered
                else "Check what changes on scroll (a compact header, a re-render) and whether the "
                "click handler still runs."
            )
            bugs.append(
                _deterministic(
                    title=f"'{cta.name}' does nothing once the page is scrolled "
                    f"({_path(page.url)}, {widths[0]} px)",
                    severity="high",
                    category="functional",
                    page_url=page.url,
                    expected=f"'{cta.name}' works wherever the page is scrolled.",
                    actual=f"Clicked at its centre in a fresh page: it works at {works}; it does "
                    f"nothing at {fails}: no new page, request, page change or focus.{instead}",
                    repro_steps=[
                        f"Open {page.url} in a {widths[0]} px wide window",
                        "Scroll down to the middle of the page",
                        f"Click '{cta.name}'",
                        "Nothing happens; scroll back to the top and it works",
                    ],
                    evidence={
                        "check": "dead-click",
                        "cta": cta.name,
                        "selector": cta.selector,
                        "href": cta.href,
                        "trials": [t.model_dump() for t in cta.trials],
                        "covered_by": covered[0].hit if covered else None,
                        "suggested_fix": fix,
                        "pages": [page.url],
                    },
                    screenshot=_first_shot(t for t in dead if t.viewport_width == widths[0]),
                )
            )
    return bugs


def _dead_controls(pages: list[PageResult]) -> list[BugReport]:
    """D140: a link or button that does nothing when clicked, wherever the page is scrolled: a
    start-page CTA dead at every position of the matrix at some width, or a click of the
    agent's that did nothing and still does nothing on a fresh load of its page. One finding
    per control, listing every page it is dead on. Medium: a visitor clicks and nothing
    happens (no new page, request, change, focus, dialog or tab)."""
    groups: dict[tuple[str, str], list[tuple[PageResult, DeadClick]]] = defaultdict(list)
    for page in pages:
        for click in page.dead_clicks:
            confirmed = click.source == "matrix" or click.rechecked
            if confirmed and not click.state_dependent and click.dead_widths:
                groups[(click.name, click.selector)].append((page, click))
    bugs = []
    for (name, selector), found in groups.items():
        page, click = found[0]
        urls = [p.url for p, _ in found]
        width = click.dead_widths[0]
        where = _path(page.url) if len(urls) == 1 else f"{len(urls)} pages"
        how = (
            "at the top, the middle and near the bottom of the page"
            if click.source == "matrix"
            else "where the agent clicked it, and again on a fresh load of the page"
        )
        bugs.append(
            _deterministic(
                title=f"'{name}' does nothing when clicked ({where}, {width} px)",
                severity="medium",
                category="functional",
                page_url=page.url,
                expected=f"Clicking '{name}' does something: opens a page, sends a request, "
                "changes the page or moves focus.",
                actual=f"Clicked at its centre with nothing on top of it, {how}: for "
                f"{WATCH_SECONDS} s nothing happened (no new page or history entry, request, "
                "visible change, scrolling, focus move, dialog, tab or download).",
                repro_steps=[
                    f"Open {page.url} in a {width} px wide window",
                    f"Click '{name}'",
                    "Nothing happens",
                ],
                evidence={
                    "check": "dead-control",
                    "control": name,
                    "selector": selector,
                    "href": click.href,
                    "source": click.source,
                    "trials": [t.model_dump() for t in click.trials],
                    "suggested_fix": "Check that the click handler is attached and runs (a "
                    "console error, a handler on the wrong element, a missing href or a "
                    "preventDefault with nothing after it).",
                    "pages": urls,
                },
                screenshot=_first_shot(t for t in click.trials if t.viewport_width == width),
            )
        )
    return bugs


def _stale_deploys(pages: list[PageResult]) -> list[BugReport]:
    """A7 (D145): a missing file next to the page's own scripts answered with the app's HTML
    page (200) instead of a 404. High when the HTML page may also be cached past a deploy and
    loads hashed bundles: then pages browsers kept load blank after every deploy."""
    from worker.static_probe import html_may_outlive_a_deploy

    bugs = []
    for page in pages:
        probe = page.static_probe
        if probe is None or not probe.html_fallbacks:
            continue
        first = probe.html_fallbacks[0]
        folder = urlsplit(first["url"]).path.rsplit("/", 1)[0] + "/"
        cached = html_may_outlive_a_deploy(probe.cache_control)
        high = cached and probe.hashed_bundle is not None
        caching = (
            f"Cache-Control: {probe.cache_control}" if probe.cache_control else "no Cache-Control"
        )
        bundle = urlsplit(probe.hashed_bundle).path if probe.hashed_bundle else None
        consequence = (
            f" The page itself is sent with {caching} and loads hashed bundles ({bundle}): after "
            "every deploy, a browser that kept the old page asks for scripts that are gone, gets "
            "HTML, and shows a blank page (\"Unexpected token '<'\" in the console)."
            if high
            else ""
        )
        bugs.append(
            _deterministic(
                title="Missing script files return the HTML page instead of 404, so after every "
                "deploy, pages browsers cached earlier load blank"
                if high
                else f"Missing files under {folder} return the HTML page instead of 404",
                severity="high" if high else "medium",
                category="functional",
                page_url=page.url,
                expected=f"A file that doesn't exist under {folder} returns 404, and HTML pages "
                "are sent with Cache-Control: no-cache, so a browser never runs an old page "
                "against files a deploy removed.",
                actual=f"GET {urlsplit(first['url']).path} returned {first['status']} "
                f"{first['content_type']} (the app's page).{consequence}",
                repro_steps=[
                    f"Open {page.url}",
                    f"Request {first['url']} (a file that doesn't exist)",
                    "It returns the HTML page with status 200, not a 404",
                ],
                evidence={
                    "check": "static-fallback",
                    "probes": probe.probes,
                    "html_cache_control": probe.cache_control,
                    "html_may_be_cached": cached,
                    "hashed_bundle": probe.hashed_bundle,
                    "suggested_fix": "Answer missing files under the asset folders with 404 "
                    "(keep them out of the single-page app's fallback) and send "
                    "Cache-Control: no-cache on index.html.",
                    "pages": [page.url],
                },
            )
        )
    return bugs


HOME_LABELS = {"home", "homepage", "home page", "start", "start page", "main page", "back home"}
STOP_WORDS = {"the", "a", "an", "and", "of", "to", "our", "your", "for", "in", "on", "&"}


def _words(text: str | None) -> set[str]:
    return {w for w in re.findall(r"\w{2,}", (text or "").lower()) if w not in STOP_WORDS}


def _names_target(label: str, target: PageResult | None) -> bool:
    """Does the label name the page it leads to (its title or main heading)?"""
    if target is None:
        return False
    names = _words(target.title) | _words(target.heading)
    words = _words(label)
    return bool(words) and (words <= names or bool(_words(target.heading)) and _words(
        target.heading) <= words)  # fmt: skip


def _link_targets(pages: list[PageResult]) -> list[BugReport]:
    """A4 (D147): menus whose labels don't match where they lead, in the header, navigation or
    footer: a link named after a page that leads to the home page, or different labels in the
    same area that lead to the same page (one of them not naming it). The site's logo and links
    named after the page they lead to are fine. One finding per problem across pages; low."""
    by_url = {_no_slash(p.url): p for p in pages}
    found: dict[tuple, dict] = {}
    for page in pages:
        root = _no_slash(f"{urlsplit(page.url).scheme}://{urlsplit(page.url).netloc}/")
        links = [link for link in page.nav_links if not link.get("brand")]
        for link in links:
            target = _no_slash(link["href"])
            label = link["label"]
            if target != root or label.lower() in HOME_LABELS:
                continue
            if _names_target(label, by_url.get(target)):
                continue
            key = ("home", link["area"], label, target)
            found.setdefault(key, {"pages": []})["pages"].append(page.url)
        groups: dict[tuple[str, str], set[str]] = defaultdict(set)
        for link in links:
            groups[(link["area"], _no_slash(link["href"]))].add(link["label"])
        for (area, target), labels in groups.items():
            distinct = {label.lower(): label for label in labels}
            if len(distinct) < 2 or target == root:
                continue  # the home page's own links are judged above
            if all(_names_target(label, by_url.get(target)) for label in distinct.values()):
                continue
            key = ("same", area, tuple(sorted(distinct.values())), target)
            found.setdefault(key, {"pages": []})["pages"].append(page.url)
    bugs = []
    for (kind, area, labels, target), group in found.items():
        urls = _unique(group["pages"])
        where = _path(urls[0]) if len(urls) == 1 else f"{len(urls)} pages"
        place = "the navigation" if area == "navigation" else f"the {area}"
        if kind == "home":
            title = f"'{labels}' in {place} leads to the home page ({where})"
            expected = f"A link labelled '{labels}' leads to that page."
            actual = f"'{labels}' in {place} goes to {_path(target)}, the home page."
            named = [labels]
        else:
            named = list(labels)
            quoted = " and ".join(f"'{label}'" for label in named)
            title = f"{quoted} in {place} both lead to {_path(target)} ({where})"
            expected = "Different links in one menu lead to different pages."
            actual = f"{quoted} in {place} lead to the same page, {_path(target)}."
        bugs.append(
            _deterministic(
                title=title,
                severity="low",
                category="content",
                page_url=urls[0],
                expected=expected,
                actual=actual,
                repro_steps=[f"Open {urls[0]}", f"Follow {named[0]!r} in {place}"],
                evidence={
                    "check": "link-target",
                    "kind": kind,
                    "area": area,
                    "labels": named,
                    "target": target,
                    "suggested_fix": "Point the link at the page its label names, or rename it.",
                    "pages": urls,
                },
            )
        )
    return bugs


def _localisation(pages: list[PageResult]) -> list[BugReport]:
    """A6 (D148): pages visited in English and in another language, paired by URL. Untranslated
    text, an English title or description, text cut off only in the translation, English toasts.
    One finding per kind and language, listing the pages."""
    from worker.localisation import english_like, language, pair_key

    by_key: dict[str, dict[str, PageResult]] = defaultdict(dict)
    for page in pages:
        lang = language(page.url, page.page_text)
        if page.page_text is not None and lang:
            by_key[pair_key(page.url)].setdefault(lang, page)
    found: dict[tuple[str, str], dict] = {}

    def note(kind: str, lang: str, page: PageResult, item: str) -> None:
        group = found.setdefault((kind, lang), {"items": [], "pages": []})
        if item not in group["items"]:
            group["items"].append(item)
        if page.url not in group["pages"]:
            group["pages"].append(page.url)

    for versions in by_key.values():
        english = versions.get("en")
        for lang, page in versions.items():
            if lang == "en":
                continue
            text = page.page_text
            for toast in text.toasts:
                if english_like(toast):
                    note("toast", lang, page, toast)
            if english is None:
                continue
            en = english.page_text
            same = set(text.texts) & set(en.texts)
            names = _site_names(en.title)  # the site's own name stays as it is
            for item in text.texts:
                if item in same and item not in names and english_like(item):
                    note("text", lang, page, item)
            for field in ("title", "description"):
                value = getattr(text, field)
                if value and value == getattr(en, field) and english_like(value):
                    note(field, lang, page, value)
            cut_in_english = {t["selector"] for t in en.truncated}
            for cut in text.truncated:
                if cut["selector"] not in cut_in_english:  # the English one fits
                    note("truncated", lang, page, f"{cut['tag']} '{cut['text']}'")
    bugs = []
    words = {
        "text": "Untranslated text",
        "toast": "English message",
        "title": "English page title",
        "description": "English page description",
        "truncated": "Text cut off",
    }
    for (kind, lang), group in found.items():
        items, urls = group["items"], _unique(group["pages"])
        where = (
            f"the {lang.upper()} page" if len(urls) == 1 else f"{len(urls)} {lang.upper()} pages"
        )
        listed = ", ".join(f"'{i}'" if kind != "truncated" else i for i in items[:6])
        more = f" and {len(items) - 6} more" if len(items) > 6 else ""
        expected = (
            f"The {lang.upper()} version shows the same text in full, as the English one does."
            if kind == "truncated"
            else f"Everything on the {lang.upper()} version is in that language."
        )
        bugs.append(
            _deterministic(
                title=f"{words[kind]} on {where}: {listed}{more}",
                severity="medium" if kind == "truncated" else "low",
                category="localisation",
                page_url=urls[0],
                expected=expected,
                actual=(
                    f"Cut off on {where} while the English version fits: {listed}{more}."
                    if kind == "truncated"
                    else f"Still in English on {where}: {listed}{more}."
                ),
                repro_steps=[f"Open {urls[0]}", "Compare it with the English version"],
                evidence={
                    "check": f"l10n-{kind}",
                    "language": lang,
                    "items": items,
                    "pages": urls,
                },
            )
        )
    return bugs


def _site_names(title: str | None) -> set[str]:
    """The parts of a page title around its separators ("Exchange — Demo Exchange"): the site's
    name is one of them, and a name isn't translated."""
    return {part.strip() for part in re.split(r"\s+[—–|·:-]\s+", title or "") if part.strip()}


def _scroll_traps(pages: list[PageResult]) -> list[BugReport]:
    """A9 (D150): an element over which the mouse wheel doesn't scroll the page (a map that zooms
    instead). One per element across pages; low (the page scrolls elsewhere)."""
    groups: dict[str, list[tuple[PageResult, dict]]] = defaultdict(list)
    for page in pages:
        for trap in page.scroll_traps:
            groups[trap["selector"]].append((page, trap))
    bugs = []
    for selector, seen in groups.items():
        page, trap = seen[0]
        urls = _unique(p.url for p, _ in seen)
        what = f"the {trap['tag']}" + (
            f" '{trap['label']}'" if trap.get("label") else f" ({selector})"
        )
        bugs.append(
            _deterministic(
                title=f"The page doesn't scroll when the mouse wheel is over {what} "
                f"({_path(page.url)})",
                severity="low",
                category="usability",
                page_url=page.url,
                expected="Turning the mouse wheel scrolls the page, wherever the pointer is; an "
                "embedded map zooms only with Ctrl (or a click first).",
                actual=f"With the pointer over {what}, {trap['wheel_px']} px of wheel scrolled "
                "neither the page nor the element: it takes the wheel (a map zooming), and a "
                "visitor scrolling down gets stuck there.",
                repro_steps=[
                    f"Open {page.url} in a {trap['viewport_width']} px wide window",
                    f"Scroll until {what} is under the mouse pointer",
                    "Keep turning the wheel: the page stops scrolling",
                ],
                evidence={
                    "check": "scroll-trap",
                    **trap,
                    "suggested_fix": "Zoom only with Ctrl or after a click on the map (most map "
                    "libraries call it cooperative gestures or scrollWheelZoom: false).",
                    "pages": urls,
                },
            )
        )
    return bugs


def _covered_controls(pages: list[PageResult]) -> list[BugReport]:
    """A9 (D150): a link or button a fixed or sticky element covers at every scroll position at
    phone width: it can't be tapped. One per control across pages; medium."""
    groups: dict[tuple[str, str], list[tuple[PageResult, dict]]] = defaultdict(list)
    for page in pages:
        for item in page.covered_controls:
            groups[(item["name"], item["selector"])].append((page, item))
    bugs = []
    for (name, selector), seen in groups.items():
        page, item = seen[0]
        urls = _unique(p.url for p, _ in seen)
        where = _path(page.url) if len(urls) == 1 else f"{len(urls)} pages"
        cover = item["cover"]["name"] or item["cover"]["selector"]
        width = item["viewport_width"]
        label = name or selector
        bugs.append(
            _deterministic(
                title=f"The floating '{cover}' covers '{label}' on a phone ({where}, {width} px)",
                severity="medium",
                category="layout",
                page_url=page.url,
                expected=f"'{label}' can be tapped at some scroll position: nothing fixed on the "
                "screen sits on it, or the page leaves room to scroll it clear.",
                actual=f"At every scroll position where '{label}' is on the screen "
                f"({', '.join(str(y) for y in item['scroll_ys'][:5])} px), a tap at its centre "
                f"lands on '{cover}', which stays fixed on top of it.",
                repro_steps=[
                    f"Open {page.url} in a {width} px wide window",
                    f"Scroll until '{label}' is on the screen",
                    f"Tap it: '{cover}' takes the tap",
                ],
                evidence={
                    "check": "covered-control",
                    "control": label,
                    "selector": selector,
                    "cover": item["cover"],
                    "scroll_ys": item["scroll_ys"],
                    "viewport_width": width,
                    "suggested_fix": "Leave room for the floating element (padding at the end of "
                    "the page equal to its height), or move or hide it where it covers controls.",
                    "pages": urls,
                },
                screenshot=item.get("screenshot"),
            )
        )
    return bugs


def _no_slash(url: str) -> str:
    """A URL for comparing targets: no fragment, no trailing slash on the path."""
    parts = urlsplit(url)
    path = parts.path.rstrip("/") or "/"
    return f"{parts.scheme}://{parts.netloc}{path}" + (f"?{parts.query}" if parts.query else "")


def _polling(pages: list[PageResult]) -> list[BugReport]:
    """A3 (D146): a GET the start page repeats on a timer with nobody using it, each answer
    over POLL_BODY_BYTES: what one open tab costs the visitor's data plan and the server."""
    from worker.api_efficiency import POLL_BODY_BYTES

    bugs = []
    for page in pages:
        for poll in page.polling:
            if poll.body_bytes < POLL_BODY_BYTES:
                continue  # a health check or a small status poll
            each, hourly = _size(poll.body_bytes), _size(poll.bytes_per_hour)
            path = poll.endpoint.split(" ", 1)[1]
            bugs.append(
                _deterministic(
                    title=f"{poll.endpoint} is fetched every {poll.interval_s:g} s with nobody "
                    f"using the page (about {each} each, about {hourly} per hour per open tab)",
                    severity="medium",
                    category="performance",
                    page_url=page.url,
                    expected="A page left open doesn't download large answers again and again: "
                    "it asks for changes only, polls rarely, or stops while the tab is hidden.",
                    actual=f"Left alone for {poll.watched_s} s, the page requested {path} "
                    f"{poll.count} times, about every {poll.interval_s:g} s, about {each} each "
                    f"time: about {hourly} per hour for each open tab.",
                    repro_steps=[
                        f"Open {page.url} and the browser's network panel",
                        "Don't touch the page for a minute",
                        f"{path} is downloaded again every {poll.interval_s:g} s",
                    ],
                    evidence={
                        "check": "polling",
                        **poll.model_dump(),
                        "bytes_per_hour": poll.bytes_per_hour,
                        "suggested_fix": "Poll less often, only while the tab is visible "
                        "(document.visibilityState), or ask for what changed since the last "
                        "answer (ETag/If-None-Match, a 'since' parameter, a push channel).",
                        "pages": [page.url],
                    },
                )
            )
    return bugs


def _duplicate_requests(pages: list[PageResult]) -> list[BugReport]:
    """A3 (D146): the same GET with the same answer several times in one page load. One
    finding per endpoint, listing the pages; low (wasted requests, not a broken page)."""
    groups: dict[str, list[tuple[PageResult, int]]] = defaultdict(list)
    for page in pages:
        for dup in page.duplicate_requests:
            groups[dup.endpoint].append((page, dup.count))
    bugs = []
    for endpoint, seen in groups.items():
        page, count = max(seen, key=lambda item: item[1])
        urls = _unique(p.url for p, _ in seen)
        where = _path(urls[0]) if len(urls) == 1 else f"{len(urls)} pages"
        bugs.append(
            _deterministic(
                title=f"{endpoint} is requested {count} times per page load with the same answer "
                f"({where})",
                severity="low",
                category="performance",
                page_url=page.url,
                expected="Each piece of data is requested once per page load and shared by the "
                "parts of the page that need it.",
                actual=f"Loading {_path(page.url)} requested {endpoint.split(' ', 1)[1]} {count} "
                "times, each answer the same.",
                repro_steps=[
                    f"Open {page.url} with the browser's network panel open",
                    f"Filter on {endpoint.split(' ', 1)[1]}: {count} identical requests",
                ],
                evidence={
                    "check": "duplicate-requests",
                    "endpoint": endpoint,
                    "count": count,
                    "counts": {p.url: n for p, n in seen},
                    "suggested_fix": "Fetch it once (a shared store, a cached promise, a query "
                    "library) and let every component read the same answer.",
                    "pages": urls,
                },
            )
        )
    return bugs


ADMIN_PATH = re.compile(r"(?:^|[/_-])(admin|internal|backoffice|staff)(?:$|[/_-])", re.I)


def _internal_fields(pages: list[PageResult]) -> list[BugReport]:
    """A3 (D146), signed-out runs only: a public API answer with internal-looking field names
    (commission, override, cost, margin, admin, internal), or from an admin-looking path. Low and
    worded as a question: the team knows whether it's meant to be public. Values are never
    kept; obvious secrets are _api_bodies' (higher) findings."""
    groups: dict[str, dict] = {}
    for page in pages:
        for call in page.api_calls:
            ok = call.status is not None and 200 <= call.status < 300
            admin = bool(ADMIN_PATH.search(urlsplit(call.url).path))
            if not ok or call.method != "GET" or not (call.internal_fields or admin):
                continue
            endpoint = endpoint_of(call.method, call.url)
            group = groups.setdefault(endpoint, {"fields": [], "pages": [], "admin": admin})
            group["fields"] += [f for f in call.internal_fields if f not in group["fields"]]
            if page.url not in group["pages"]:
                group["pages"].append(page.url)
    bugs = []
    for endpoint, group in groups.items():
        fields = group["fields"][:8]
        why = (
            f"internal-looking fields: {', '.join(fields)}"
            if fields
            else "it comes from an admin-looking path"
        )
        bugs.append(
            _deterministic(
                title=f"Public API answer with internal-looking fields: {endpoint} (worth "
                "confirming this is meant to be public)"
                if fields
                else f"Public API answer from an admin-looking path: {endpoint} (worth "
                "confirming this is meant to be public)",
                severity="low",
                category="security",
                page_url=group["pages"][0],
                expected="What a signed-out visitor's browser receives is meant for visitors.",
                actual=f"Signed out, {endpoint} answered with {why}. Worth confirming this is "
                "meant to be public.",
                repro_steps=[
                    f"Signed out, open {group['pages'][0]} with the browser's network panel",
                    f"Open the answer of {endpoint.split(' ', 1)[1]}",
                ],
                evidence={
                    "check": "internal-fields",
                    "endpoint": endpoint,
                    "fields": fields,
                    "admin_path": group["admin"],
                    "suggested_fix": "Leave internal fields out of public answers (a separate "
                    "public serializer), or confirm they're meant to be seen.",
                    "pages": group["pages"],
                },
            )
        )
    return bugs


def _size(n: int) -> str:
    """Bytes for people: "150 KB", "36 MB"."""
    if n >= 1_000_000:
        return f"{n / 1_000_000:.0f} MB" if n >= 10_000_000 else f"{n / 1_000_000:.1f} MB"
    return f"{max(n // 1000, 1)} KB"


def _meta(pages: list[PageResult]) -> list[BugReport]:
    """Metadata problems: pages with exactly the same problems share one finding (a site-wide
    template), pages whose problems differ get their own."""
    groups: dict[tuple[str, ...], list[str]] = defaultdict(list)
    for page in pages:
        if page.meta and page.meta.problems:
            groups[tuple(page.meta.problems)].append(page.url)
    bugs = []
    for problems, urls in groups.items():
        urls = _unique(urls)
        where = _path(urls[0]) if len(urls) == 1 else f"{len(urls)} pages"
        bugs.append(
            _deterministic(
                title=f"Sharing and icon metadata incomplete on {where}",
                severity="low",
                category="seo",
                page_url=urls[0],
                expected="Open Graph tags (og:title, og:description, og:url, a real og:image), "
                "twitter:card, a canonical link, a favicon and an apple-touch-icon.",
                actual="; ".join(problems),
                repro_steps=[f"Open {urls[0]}", "View the page source's <head>"],
                evidence={"check": "meta", "problems": list(problems), "pages": urls},
            )
        )
    return bugs


def _is_error(status: int | None) -> bool:
    return status is not None and status >= 400


def _unique(items) -> list:
    return list(dict.fromkeys(items))


def _short(text: str, limit: int = 80) -> str:
    first_line = text.splitlines()[0] if text else ""
    return first_line if len(first_line) <= limit else first_line[: limit - 1] + "…"


def _path(url: str) -> str:
    parts = urlsplit(url)
    return (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
