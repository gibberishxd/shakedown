"""A5: read-only mode, for a live site where a test must never send data.

The owner ticks "live site: never send data" and every browser context of the run refuses
anything that could change the site: every method but GET/HEAD/OPTIONS (forms, fetches,
beacons), WebSockets (never connected) and service workers (blocked when the context opens:
requests a worker makes skip our routes). Signing in is the one exception
(`NetworkGuard.allow_sending`).

Each refusal is recorded on the guard (page, method, URL). That is what lets a failed request
be attributed: Chrome reports our abort as net::ERR_BLOCKED_BY_CLIENT, and only when that exact
method and URL was refused by us is it ours; anything else stays the site's finding.
"""

import re

from playwright.sync_api import BrowserContext, Route, WebSocketRoute
from playwright.sync_api import Error as PlaywrightError

from worker.safety.network import NetworkGuard, RefusedSend
from worker.safety.secrets import redact

EVERY_URL = re.compile(".*")


def context_options(guard: NetworkGuard) -> dict:
    """Extra options for `browser.new_context` in read-only mode."""
    return {"service_workers": "block"} if guard.read_only else {}


def install_read_only(context: BrowserContext, guard: NetworkGuard) -> None:
    """Refuse every send in `context` while `guard.read_only` (nothing in another mode).

    A page's own route (deep mode's toolbox has one) runs first and must `route.fallback()` to
    reach this one."""
    if not guard.read_only:
        return

    def on_request(route: Route) -> None:
        request = route.request
        if not guard.refuses_send(request.method):
            route.fallback()
            return
        guard.note_refused(_page_url(request), request.method, request.url)
        route.abort("blockedbyclient")

    def on_websocket(ws: WebSocketRoute) -> None:
        # Never calling connect_to_server: the page's socket talks to no one. ws.close() would
        # hold up page loads, so it's left open.
        if guard.refuses_send("WEBSOCKET"):
            guard.note_refused("", "WEBSOCKET", ws.url)
        else:
            ws.connect_to_server()

    context.route("**/*", on_request)
    context.route_web_socket(EVERY_URL, on_websocket)


def refused_lines(refused: list[RefusedSend]) -> list[str]:
    """Each refused send once, as "METHOD url", secrets in the URL redacted."""
    lines: list[str] = []
    for send in refused:
        line = redact(send.line)
        if line not in lines:
            lines.append(line)
    return lines


def read_only_events(refused: list[RefusedSend]) -> list[str]:
    """What the agent is told: the send never left the browser, by our choice. A form that
    seems to do nothing after it is read-only mode, not a bug to report."""
    return [
        f"read-only: {line} was not sent (Shakedown's read-only mode kept it from the site; "
        "what happens next is ours, not a site bug)"
        for line in refused_lines(refused)
    ]


def _page_url(request) -> str:
    """The page a request came from ("" when it has none, or it's gone)."""
    try:
        return request.frame.page.url
    except PlaywrightError:
        return ""
