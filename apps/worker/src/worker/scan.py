"""The passive scan: crawl the target through the safety proxy and run every check.

Passive means look-only (rule 6.2): the browser loads pages and follows links, and nothing else.
"""

import itertools
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime

from playwright.sync_api import Browser, BrowserContext, sync_playwright

from worker.browser import VIEWPORTS, VisitOptions, visit_page
from worker.config import Settings
from worker.crawler import crawl
from worker.findings import findings_from_pages
from worker.login import LoginConfig, SignInFailed, is_logout_link, sign_in
from worker.report import BrokenLink, PageResult, Report
from worker.safety.network import BlockedError, NetworkGuard, dev_allowed_local
from worker.safety.proxy import GuardProxy
from worker.safety.read_only import context_options, install_read_only, refused_lines
from worker.storage import Storage
from worker.urls import is_same_origin

VIEWPORT = VIEWPORTS["desktop"]
# What a real user's browser allows a site after a click (or the user's yes): without them,
# headless Chromium throws NotAllowedError on a "Copy" button, our browser's error and not the
# site's (OPEN_QUESTIONS 8). The clipboard here is the headless browser's own, in memory.
BROWSER_PERMISSIONS = ["clipboard-read", "clipboard-write"]


def make_guard(settings: Settings, target_url: str, read_only: bool = False) -> NetworkGuard:
    """In dev mode our own demo shops on localhost are allowed; everything else must be public.

    `read_only` (A5): the run's "live site: never send data"."""
    allowed = dev_allowed_local(settings.demo_urls()) if settings.dev_mode else set()
    return NetworkGuard(allowed_local=allowed, target_url=target_url, read_only=read_only)


def sign_in_through(guard: NetworkGuard, context: BrowserContext, login: LoginConfig):
    """Sign in, sending the form even in read-only mode (A5): the one send it allows."""
    with guard.allow_sending():
        return sign_in(context, login)


@contextmanager
def guarded_context(
    settings: Settings,
    target_url: str,
    browser: Browser | None = None,
    login: LoginConfig | None = None,
    viewport: dict | None = None,
    read_only: bool = False,
) -> Iterator[tuple[BrowserContext, NetworkGuard]]:
    """A browser context whose traffic goes through the safety proxy (rule 6.1).

    Pass `browser` to reuse one (tests); otherwise a browser is launched and closed here.
    """
    with guarded_browser(settings, target_url, browser, login, viewport, read_only) as (
        new_context,
        guard,
    ):
        context = new_context()
        try:
            yield context, guard
        finally:
            context.close()


@contextmanager
def guarded_browser(
    settings: Settings,
    target_url: str,
    browser: Browser | None = None,
    login: LoginConfig | None = None,
    viewport: dict | None = None,
    read_only: bool = False,
) -> Iterator[tuple[Callable[[], BrowserContext], NetworkGuard]]:
    """One browser and safety proxy, and a function that opens fresh contexts through it.

    For work that needs a clean browser state several times (replaying each report): a new
    context is cheap (no cookies, no storage, nothing from the one before), launching a
    browser and proxy isn't. The caller closes each context it opens.

    With `login`, every context is signed in before it is handed out (the crawl, the agent and
    each replay alike); if signing in fails, SignInFailed says why, without any secret.

    `viewport`: the screen size every context opens at (a run's own viewport); default desktop.

    `read_only` (A5): every context refuses to send data (safety/read_only.py), signing in
    aside; the guard records what it refused.
    """
    guard = make_guard(settings, target_url, read_only)
    reason = guard.check(target_url)
    if reason:
        raise BlockedError(f"target not allowed: {reason}")
    with GuardProxy(guard) as proxy, ExitStack() as stack:
        if browser is None:
            playwright = stack.enter_context(sync_playwright())
            browser = playwright.chromium.launch()
            stack.callback(browser.close)
        launched = browser

        def new_context() -> BrowserContext:
            context = launched.new_context(
                proxy=proxy.playwright_config,
                viewport=viewport or VIEWPORT,
                permissions=BROWSER_PERMISSIONS,
                **context_options(guard),
            )
            install_read_only(context, guard)
            if login is not None:
                result = sign_in_through(guard, context, login)
                if not result.ok:
                    context.close()
                    raise SignInFailed(result.detail)
            return context

        yield new_context, guard


def passive_scan(
    target_url: str,
    settings: Settings,
    storage: Storage,
    key_prefix: str,
    on_page: Callable[[PageResult], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    browser: Browser | None = None,
    login: LoginConfig | None = None,
    viewport: dict | None = None,
    read_only: bool = False,
) -> Report:
    """Crawl and check `target_url`: look only, follow links, run every deterministic check.

    With `login`, the crawl runs signed in and never follows a link that would log it out.
    `read_only` (A5): what a page tried to send is refused and kept on the page."""
    started = datetime.now(UTC)
    counter = itertools.count(1)

    number = 0

    def save(png: bytes, url: str) -> str:
        nonlocal number
        number = next(counter)
        return storage.save(f"{key_prefix}/page-{number:03d}.png", png)

    def save_mobile(png: bytes, url: str) -> str:
        return storage.save(f"{key_prefix}/page-{number:03d}-mobile.png", png)

    evidence = itertools.count(1)

    def save_evidence(png: bytes, label: str) -> str:
        return storage.save(f"{key_prefix}/page-{number:03d}-{label}-{next(evidence)}.png", png)

    with guarded_context(settings, target_url, browser, login, viewport, read_only) as (
        context,
        guard,
    ):
        options = VisitOptions(
            save_screenshot=save,
            save_mobile_screenshot=save_mobile,
            save_evidence=save_evidence,
            ours=guard.caused,
        )

        def visit(url: str) -> tuple[PageResult, list[str]]:
            blocked_before = len(guard.blocked)
            refused_before = len(guard.refused_sends)
            page, links = visit_page(context, url, options)
            page.blocked_requests = [b.url for b in guard.blocked[blocked_before:]]
            page.read_only_blocked = refused_lines(guard.refused_sends[refused_before:])
            return page, links

        pages = crawl(
            target_url,
            visit,
            max_pages=settings.max_pages,
            max_depth=settings.max_depth,
            on_page=on_page,
            should_stop=should_stop,
            skip_link=is_logout_link if login else None,
        )
        idle = None
        if settings.idle_watch_seconds > 0 and pages and pages[0].status is not None:
            # A3 (D146): the start page left open while the next checks run in other tabs.
            from worker.api_efficiency import IdleWatch

            if pages[0].status < 400 and not (should_stop and should_stop()):
                idle = IdleWatch(context, pages[0].url)
        if settings.cta_matrix and pages and not (should_stop and should_stop()):
            # A2 (D138): the start page's primary calls to action, clicked at the top, middle
            # and bottom of the page, at the run's width and on a phone.
            from worker.browser import VIEWPORTS
            from worker.dead_clicks import cta_matrix

            start = pages[0]
            if start.status is not None and start.status < 400:
                widths = [viewport or VIEWPORT, VIEWPORTS["mobile"]]
                start.dead_clicks = cta_matrix(
                    context,
                    start.url,
                    widths,
                    signed_in=login is not None,
                    save=lambda png, label: storage.save(
                        f"{key_prefix}/matrix-{label}-{next(evidence)}.png", png
                    ),
                )
        if pages and not (should_stop and should_stop()):
            # A7 (D145): missing files next to the start page's own scripts, and its HTML's
            # caching (two to four GETs).
            from worker.static_probe import probe_static

            start = pages[0]
            if start.status is not None and start.status < 400:
                start.static_probe = probe_static(context, start.url)
        if idle is not None:
            pages[0].polling = idle.finish(settings.idle_watch_seconds)

    return Report(
        target=target_url,
        started_at=started,
        finished_at=datetime.now(UTC),
        pages=pages,
        broken_links=_broken_links(pages),
        bugs=findings_from_pages(pages, signed_in=login is not None),
    )


def is_demo_target(settings: Settings, target_url: str) -> bool:
    """Is the target one of our demo shops? (Interactive mode and the test card are OK there.)"""
    return any(is_same_origin(target_url, url) for url in settings.demo_urls())


def _broken_links(pages: list[PageResult]) -> list[BrokenLink]:
    links: dict[str, BrokenLink] = {}
    for page in pages:
        broken = page.error or page.soft_404 or (page.status is not None and page.status >= 400)
        if page.found_on and broken:
            link = links.setdefault(
                page.url, BrokenLink(url=page.url, status=page.status, found_on=[])
            )
            link.found_on.append(page.found_on)
    return list(links.values())
