"""A2: primary calls to action that work at the top of the page and do nothing once it is
scrolled (or the other way round): a click that lands on something else, or nothing happens."""

from worker.dead_clicks import cta_matrix, primary_ctas
from worker.deep.toolbox import intercepted_by

DESKTOP = {"width": 1280, "height": 700}


def test_the_header_links_are_the_primary_ctas(context, site_url):
    page = context.new_page()
    page.goto(f"{site_url}/sticky-cta.html")
    names = [c.name for c in primary_ctas(page)]
    assert names == ["Home", "Log in", "Create account"]


def test_a_cta_that_dies_once_the_page_is_scrolled_is_a_high_finding(context, site_url):
    from worker.findings import findings_from_pages
    from worker.report import PageResult

    url = f"{site_url}/sticky-cta.html"
    results = cta_matrix(context, url, [DESKTOP])
    login = next(r for r in results if r.name == "Log in")
    by_position = {t.position: t for t in login.trials}
    assert by_position["top"].effects  # it navigates at the top
    assert by_position["middle"].effects == [] and by_position["bottom"].effects == []
    assert by_position["middle"].on_target is False
    assert "span" in by_position["middle"].hit.lower()  # the copy on top takes the click
    assert login.state_dependent is True

    page = PageResult(url=url, status=200, dead_clicks=results)
    bugs = [b for b in findings_from_pages([page]) if b.evidence.get("check") == "dead-click"]
    assert {b.evidence["cta"] for b in bugs} == {"Home", "Log in", "Create account"}
    login_bug = next(b for b in bugs if b.evidence["cta"] == "Log in")
    assert login_bug.severity == "high"
    assert "it works at the top" in login_bug.actual and "middle" in login_bug.actual
    assert "span" in login_bug.actual.lower()  # what takes the click instead


def test_the_fixed_header_works_everywhere(context, site_url):
    results = cta_matrix(context, f"{site_url}/sticky-cta.html?fixed", [DESKTOP])
    assert results and not any(r.state_dependent for r in results)
    assert all(t.effects for r in results for t in r.trials)


def test_a_page_too_short_to_scroll_gives_no_finding(context, site_url):
    results = cta_matrix(context, f"{site_url}/counter.html", [DESKTOP])
    assert not any(r.state_dependent for r in results)


def test_a_crawl_runs_the_matrix_on_the_start_page_and_reports_it(site_url, tmp_path, browser):
    from worker.config import Settings
    from worker.scan import passive_scan
    from worker.storage import LocalStorage

    settings = Settings(
        _env_file=None, dev_mode=True, data_dir=str(tmp_path), cta_matrix=True, max_pages=1,
        demo_url=site_url, clean_demo_url=site_url,
    )  # fmt: skip
    report = passive_scan(
        f"{site_url}/sticky-cta.html", settings, LocalStorage(tmp_path), "scan", browser=browser
    )
    assert report.pages[0].dead_clicks
    dead = [b for b in report.bugs if b.evidence.get("check") == "dead-click"]
    assert any(b.evidence["cta"] == "Log in" for b in dead)


def test_a_crawl_without_the_matrix_clicks_nothing(site_url, tmp_path, browser):
    from worker.config import Settings
    from worker.scan import passive_scan
    from worker.storage import LocalStorage

    settings = Settings(
        _env_file=None, dev_mode=True, data_dir=str(tmp_path), cta_matrix=False, max_pages=1,
        demo_url=site_url, clean_demo_url=site_url,
    )  # fmt: skip
    report = passive_scan(
        f"{site_url}/sticky-cta.html", settings, LocalStorage(tmp_path), "scan", browser=browser
    )
    assert report.pages[0].dead_clicks == []


def test_deep_mode_says_what_lies_on_top_when_its_click_is_intercepted(context, site_url):
    from urllib.parse import urlsplit

    from worker.deep.toolbox import Toolbox, ToolboxConfig
    from worker.safety.network import NetworkGuard

    guard = NetworkGuard(
        allowed_local={("127.0.0.1", urlsplit(site_url).port)}, target_url=f"{site_url}/"
    )
    page = context.new_page()
    page.set_viewport_size(DESKTOP)
    box = Toolbox(page, guard, ToolboxConfig(target_url=f"{site_url}/sticky-cta.html"))
    box.start()
    page.evaluate("() => window.scrollTo(0, 900)")
    page.wait_for_timeout(300)
    result = box.call("click", {"selector": "header > a:nth-of-type(2)"})
    assert result.is_error
    assert "lies on top of it" in result.text and "span" in result.text


def test_intercepted_by_reads_playwrights_call_log():
    log = (
        "Timeout 5000ms exceeded.\nCall log:\n  - waiting for element\n"
        '    - <span tabindex="-1">Log in</span> from <div aria-hidden="true" class="copy">'
        "…</div> subtree intercepts pointer events\n  - retrying click action"
    )
    assert intercepted_by(log) == '<span tabindex="-1">Log in</span>'
    assert intercepted_by("Timeout 5000ms exceeded.") is None
