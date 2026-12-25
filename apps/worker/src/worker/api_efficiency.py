"""API efficiency (A3, D146): what an open page costs while nobody touches it, and requests a
page load repeats for nothing.

Polling: the start page is opened and left alone for `idle_watch_seconds` (the CTA matrix and
the static probe run meanwhile, in other tabs). The same GET seen at least twice, once well after
the page settled, is polling; its interval and body size give an estimate per hour per open tab.
Only bodies over POLL_BODY_BYTES are reported: a health check or a small status poll is normal,
and so are analytics beacons (POSTs, pings) and WebSockets (not fetch or xhr).

Duplicates: during one page visit, the same GET with the same answer at least DUPLICATE_MIN
times (React's development mode runs effects twice, so two is not reported).
"""

import statistics
import time
from collections import defaultdict
from urllib.parse import parse_qsl, urlsplit

from playwright.sync_api import BrowserContext
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Request as PlaywrightRequest

from worker.report import ApiCall, DuplicateRequest, PolledEndpoint
from worker.urls import is_same_site
from worker.verify import NAVIGATION_TIMEOUT_MS, wait_until_quiet

POLL_BODY_BYTES = 100_000  # a poll this large each time is worth a finding
POLL_AFTER_LOAD_S = 5  # a repeat at least this long after the page settled is a timer's
MIN_GAP_S = 1.0  # gaps shorter than this are one burst, not an interval
DUPLICATE_MIN = 3


def endpoint_key(method: str, url: str) -> str:
    """`GET /path?a&b`: the query's names without their values (a cache-buster changes each
    time, the endpoint doesn't)."""
    parts = urlsplit(url)
    names = sorted({name for name, _ in parse_qsl(parts.query, keep_blank_values=True)})
    return f"{method} {parts.path or '/'}" + (f"?{'&'.join(names)}" if names else "")


class IdleWatch:
    """The start page, open and untouched: every same-site GET fetch or xhr it makes, with when
    (seconds after it settled) and how many bytes."""

    def __init__(self, context: BrowserContext, url: str):
        self.url = url
        self.seen: list[tuple[float, str, str, int]] = []  # (t, key, url, bytes)
        self.page = None
        self.settled = 0.0
        try:
            self.page = context.new_page()
            self.page.on("requestfinished", self._on_finished)
            self.page.goto(url, timeout=NAVIGATION_TIMEOUT_MS)
            wait_until_quiet(self.page)
            self.settled = time.monotonic()
        except PlaywrightError:
            self._close()

    def _on_finished(self, request: PlaywrightRequest) -> None:
        if request.method != "GET" or request.resource_type not in ("fetch", "xhr"):
            return
        if self.page is None or not is_same_site(request.url, self.page.url):
            return
        try:
            size = request.sizes().get("responseBodySize") or 0
        except PlaywrightError:
            size = 0
        t = time.monotonic() - self.settled if self.settled else 0.0
        self.seen.append((t, endpoint_key(request.method, request.url), request.url, size))

    def finish(self, seconds: float) -> list[PolledEndpoint]:
        """Wait until `seconds` after the page settled (the time other checks took counts),
        close it, and return the endpoints it polled."""
        if self.page is None:
            return []
        try:
            left = seconds - (time.monotonic() - self.settled)
            if left > 0:
                self.page.wait_for_timeout(left * 1000)
        except PlaywrightError:
            pass
        watched = time.monotonic() - self.settled
        self._close()
        return polled(self.seen, watched)

    def _close(self) -> None:
        if self.page is not None:
            try:
                self.page.close()
            except PlaywrightError:
                pass
        self.page = None


def polled(seen: list[tuple[float, str, str, int]], watched_s: float) -> list[PolledEndpoint]:
    """Endpoints requested at least twice, once at least POLL_AFTER_LOAD_S after the page
    settled: their interval (median gap) and size (median bytes)."""
    groups: dict[str, list[tuple[float, str, int]]] = defaultdict(list)
    for t, key, url, size in seen:
        groups[key].append((t, url, size))
    found = []
    for key, calls in groups.items():
        times = sorted(t for t, _, _ in calls)
        if len(times) < 2 or times[-1] < POLL_AFTER_LOAD_S:
            continue
        gaps = [b - a for a, b in zip(times, times[1:], strict=False) if b - a >= MIN_GAP_S]
        if not gaps:
            continue
        interval = statistics.median(gaps)
        size = int(statistics.median(s for _, _, s in calls))
        found.append(
            PolledEndpoint(
                endpoint=key,
                url=calls[0][1],
                count=len(calls),
                interval_s=round(interval, 1),
                body_bytes=size,
                watched_s=round(watched_s),
            )
        )
    return found


def duplicates(calls: list[ApiCall]) -> list[DuplicateRequest]:
    """GETs a page visit made at least DUPLICATE_MIN times with the same answer."""
    groups: dict[tuple[str, str], list[ApiCall]] = defaultdict(list)
    for call in calls:
        if call.method == "GET" and call.resource_type in ("fetch", "xhr") and call.body_hash:
            groups[(call.url, call.body_hash)].append(call)
    return [
        DuplicateRequest(endpoint=endpoint_key("GET", url), url=url, count=len(same))
        for (url, _), same in groups.items()
        if len(same) >= DUPLICATE_MIN
    ]
