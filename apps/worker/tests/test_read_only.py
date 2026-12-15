"""A5: read-only mode ("live site: never send data") and who a blocked request belongs to.

Read-only lives on the network guard: every browser context it opens refuses anything but
GET/HEAD/OPTIONS, blocks service workers and never connects a WebSocket. Each refused send is
recorded, so it is ours and never reported as the site's; everything else that fails stays a
site finding."""

import json
from urllib.parse import urlsplit

import pytest

from worker.browser import listen
from worker.config import Settings
from worker.findings import findings_from_pages
from worker.login import LoginConfig
from worker.report import PageResult
from worker.safety.network import BLOCKED_BY_CLIENT, NetworkGuard
from worker.scan import guarded_browser, guarded_context, passive_scan
from worker.storage import LocalStorage


def settings_for(site_url) -> Settings:
    return Settings(_env_file=None, dev_mode=True, demo_url=f"{site_url}/")


def sink(path: str) -> str:
    return f"/sink/{path}"


def wait_for(page, text: str) -> None:
    page.wait_for_function(f"document.getElementById('out').textContent === {text!r}")


# --- the guard's rule ------------------------------------------------------------------------


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "post"])
def test_read_only_refuses_every_method_that_sends_data(method):
    assert NetworkGuard(read_only=True).refuses_send(method)


@pytest.mark.parametrize("method", ["GET", "HEAD", "OPTIONS"])
def test_read_only_lets_reading_through(method):
    assert not NetworkGuard(read_only=True).refuses_send(method)


def test_without_read_only_nothing_is_refused():
    assert not NetworkGuard().refuses_send("POST")


def test_signing_in_may_send_even_in_read_only_mode():
    guard = NetworkGuard(read_only=True)
    with guard.allow_sending():
        assert not guard.refuses_send("POST")
    assert guard.refuses_send("POST")


def test_a_failure_is_ours_only_when_we_refused_that_exact_request():
    guard = NetworkGuard(read_only=True)
    guard.note_refused("https://app.test/profile", "POST", "https://app.test/api/save")
    assert guard.caused("POST", "https://app.test/api/save", "net::ERR_BLOCKED_BY_CLIENT")
    # Chrome adds a suffix when the block comes from the debugging protocol (our route).
    assert guard.caused("POST", "https://app.test/api/save", f"{BLOCKED_BY_CLIENT}.Inspector")
    # Same URL, another method; or another URL; or another kind of failure: the site's.
    assert not guard.caused("GET", "https://app.test/api/save", BLOCKED_BY_CLIENT)
    assert not guard.caused("POST", "https://app.test/api/other", BLOCKED_BY_CLIENT)
    assert not guard.caused("POST", "https://app.test/api/save", "net::ERR_FAILED")
    assert not guard.caused("POST", "https://app.test/api/save", None)


def test_a_refused_send_names_its_page_method_and_url():
    guard = NetworkGuard(read_only=True)
    guard.note_refused("https://app.test/profile", "POST", "https://app.test/api/save")
    [refused] = guard.refused_sends
    assert refused.page_url == "https://app.test/profile"
    assert refused.line == "POST https://app.test/api/save"


# --- in a real browser -----------------------------------------------------------------------


def test_a_send_never_reaches_the_site_and_is_recorded(site_url, browser, received_posts):
    with guarded_context(settings_for(site_url), f"{site_url}/", browser, read_only=True) as (
        context,
        guard,
    ):
        page = context.new_page()
        page.goto(f"{site_url}/read-only.html")
        page.click("#save")
        wait_for(page, "not sent")
    assert received_posts == []
    lines = [r.line for r in guard.refused_sends]
    assert f"POST {site_url}{sink('save')}" in lines
    assert f"POST {site_url}{sink('beacon')}" in lines
    save = next(r for r in guard.refused_sends if r.url.endswith(sink("save")))
    assert save.page_url == f"{site_url}/read-only.html"


def test_a_form_post_is_refused_too(site_url, browser, received_posts):
    with guarded_context(settings_for(site_url), f"{site_url}/", browser, read_only=True) as (
        context,
        guard,
    ):
        page = context.new_page()
        page.goto(f"{site_url}/read-only.html")
        try:
            page.click("#submit")
        except Exception:
            pass  # the form's navigation is aborted: Playwright may say so
        page.wait_for_timeout(300)
    assert received_posts == []
    assert f"POST {site_url}{sink('form')}" in [r.line for r in guard.refused_sends]


def test_without_read_only_the_send_reaches_the_site(site_url, browser, received_posts):
    with guarded_context(settings_for(site_url), f"{site_url}/", browser) as (context, guard):
        page = context.new_page()
        page.goto(f"{site_url}/read-only.html")
        page.click("#save")
        wait_for(page, "saved")
    assert sink("save") in received_posts
    assert guard.refused_sends == []


def test_a_websocket_never_connects_and_is_recorded(site_url, browser):
    with guarded_context(settings_for(site_url), f"{site_url}/", browser, read_only=True) as (
        context,
        guard,
    ):
        page = context.new_page()
        page.goto(f"{site_url}/read-only.html")
        page.click("#socket")
        page.wait_for_timeout(300)
        page.goto(f"{site_url}/about.html")  # a page load isn't held up by the socket
    host = urlsplit(site_url).netloc
    assert f"WEBSOCKET ws://{host}{sink('socket')}" in [r.line for r in guard.refused_sends]


def test_service_workers_are_blocked(site_url, browser):
    with guarded_context(settings_for(site_url), f"{site_url}/", browser, read_only=True) as (
        context,
        _guard,
    ):
        page = context.new_page()
        page.goto(f"{site_url}/read-only.html")
        # Playwright's "block" swaps register() for a stub that resolves to nothing.
        registered = page.evaluate(
            "navigator.serviceWorker.register('/sw.js')"
            ".then((r) => (r ? 'registered' : 'refused'), () => 'refused')"
        )
    assert registered == "refused"


def test_signing_in_may_send_but_the_signed_in_page_may_not(site_url, browser, received_posts):
    login = LoginConfig(
        kind="form",
        origin=site_url,
        login_url=f"{site_url}/signin-post.html",
        username="tester@example.com",
        password="s3cret-Pass!",
    )
    settings = settings_for(site_url)
    with guarded_browser(settings, f"{site_url}/", browser, login=login, read_only=True) as (
        new_context,
        guard,
    ):
        context = new_context()
        page = context.new_page()
        page.goto(f"{site_url}/read-only.html")
        page.click("#save")
        wait_for(page, "not sent")
        context.close()
    assert received_posts == [sink("login")]
    assert not any(r.url.endswith(sink("login")) for r in guard.refused_sends)


# --- attribution: ours, or the site's --------------------------------------------------------


def test_our_refusal_is_not_a_failed_request_but_the_sites_401_is(site_url, browser):
    with guarded_context(settings_for(site_url), f"{site_url}/", browser, read_only=True) as (
        context,
        guard,
    ):
        page = context.new_page()
        failed = []
        listen(page, [], failed, ours=guard.caused)
        page.goto(f"{site_url}/read-only.html")
        page.click("#save")
        wait_for(page, "not sent")
    seen = [(r.method, urlsplit(r.url).path, r.status) for r in failed]
    assert ("GET", "/status/401", 401) in seen
    assert all(path.startswith("/sink/") is False for _, path, _ in seen)
    url = page.url
    pages = [PageResult(url=url, status=200, failed_requests=failed)]
    titles = [b.title for b in findings_from_pages(pages, signed_in=True)]
    assert "GET /status/401 fails with HTTP 401" in titles
    assert not any("/sink/" in title for title in titles)


def test_a_blocked_by_client_failure_we_didnt_cause_stays_the_sites(site_url, context):
    # Something else in the page's world blocked it (not our guard): the site's finding.
    context.route("**/sink/save", lambda route: route.abort("blockedbyclient"))
    guard = NetworkGuard(read_only=True)
    page = context.new_page()
    failed = []
    listen(page, [], failed, ours=guard.caused)
    page.goto(f"{site_url}/read-only.html")
    page.click("#save")
    wait_for(page, "not sent")
    [save] = [r for r in failed if r.url.endswith(sink("save"))]
    assert save.failure.startswith(BLOCKED_BY_CLIENT)


def test_a_read_only_crawl_keeps_the_refused_sends_on_their_page(site_url, browser, tmp_path):
    report = passive_scan(
        f"{site_url}/read-only.html",
        settings_for(site_url),
        LocalStorage(tmp_path),
        "run",
        browser=browser,
        read_only=True,
    )
    [page] = report.pages
    assert f"POST {site_url}{sink('beacon')}" in page.read_only_blocked
    assert not any("/sink/" in r.url for r in page.failed_requests)
    assert any(urlsplit(r.url).path == "/status/401" for r in page.failed_requests)
    assert not any("/sink/" in b.title for b in report.bugs)
    assert json.loads(page.model_dump_json())["read_only_blocked"]


def test_a_crawl_without_read_only_refuses_nothing(site_url, browser, tmp_path, received_posts):
    report = passive_scan(
        f"{site_url}/read-only.html",
        settings_for(site_url),
        LocalStorage(tmp_path),
        "run",
        browser=browser,
    )
    assert report.pages[0].read_only_blocked == []


def test_every_context_of_a_read_only_browser_is_read_only(site_url, browser, received_posts):
    settings = settings_for(site_url)
    with guarded_browser(settings, f"{site_url}/", browser, read_only=True) as (new_context, _):
        for _ in range(2):  # a replay's fresh context too
            context = new_context()
            page = context.new_page()
            page.goto(f"{site_url}/read-only.html")
            page.click("#save")
            wait_for(page, "not sent")
            context.close()
    assert received_posts == []


# --- the agents are told, and the pages keep it ----------------------------------------------


def test_the_loop_agent_is_told_a_send_was_ours(site_url, browser):
    from worker.agent.loop import AgentConfig, AgentRun
    from worker.agent.policy import Budget
    from worker.llm import FakeClient, ToolCall

    save = 1  # read-only.html's first element
    llm = FakeClient(
        decisions=[
            ToolCall("click", {"reasoning": "test", "element_id": save}),
            ToolCall("finish", {"reasoning": "test", "summary": "done"}),
        ]
    )
    with guarded_context(settings_for(site_url), f"{site_url}/", browser, read_only=True) as (
        context,
        guard,
    ):
        config = AgentConfig(
            target_url=f"{site_url}/read-only.html",
            mode="interactive",
            budget=Budget(max_steps=5, max_seconds=30, max_cost_usd=1),
        )
        result = AgentRun(context.new_page(), llm, guard, config).run()
    after_click = llm.calls[1]["observation"]
    assert f"read-only: POST {site_url}{sink('save')} was not sent" in after_click
    page = result.pages[f"{site_url}/read-only.html"]
    assert f"POST {site_url}{sink('save')}" in page.read_only_blocked
    assert not any("/sink/" in r.url for r in page.failed_requests)


def test_deep_mode_is_told_a_send_was_ours(site_url, browser):
    from worker.deep.toolbox import Toolbox, ToolboxConfig

    with guarded_context(settings_for(site_url), f"{site_url}/", browser, read_only=True) as (
        context,
        guard,
    ):
        box = Toolbox(
            context.new_page(), guard, ToolboxConfig(target_url=f"{site_url}/read-only.html")
        )
        box.start()
        box.call("snapshot", {})
        save = next(e.id for e in box.elements if e.role == "button" and e.name == "Save")
        mark = box.mark
        result = box.call("click", {"ref": save})
        network = box.call("network", {"since": mark}).text
        box.call("snapshot", {})  # files what the click left behind
    assert f"read-only: POST {site_url}{sink('save')} was not sent" in result.text
    assert "NOT SENT (blocked by Shakedown" in network
    page = box.pages[f"{site_url}/read-only.html"]
    assert f"POST {site_url}{sink('save')}" in page.read_only_blocked
    assert not any("/sink/" in r.url for r in page.failed_requests)


def test_deep_modes_measurement_block_is_ours_not_a_site_failure(site_url, browser):
    from worker.deep.toolbox import Toolbox, ToolboxConfig

    with guarded_context(settings_for(site_url), f"{site_url}/", browser) as (context, guard):
        box = Toolbox(context.new_page(), guard, ToolboxConfig(target_url=f"{site_url}/deep.html"))
        box.start()
        box.call(
            "evaluate_js",
            {"snippet": "try { await fetch('/api/x', {method: 'POST'}) } catch (e) {} return 1"},
        )
        box.call("snapshot", {})
    failed = [r for page in box.pages.values() for r in page.failed_requests]
    assert not any(urlsplit(r.url).path == "/api/x" for r in failed)
