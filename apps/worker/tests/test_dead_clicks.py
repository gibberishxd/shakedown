"""A2: primary calls to action that work at the top of the page and do nothing once it is
scrolled (or the other way round): a click that lands on something else, or nothing happens."""

import pytest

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


# --- D140: every click watched, hide-on-scroll headers, controls dead everywhere ----------------

DEAD = "/dead-controls.html"


def _toolbox(context, site_url, path=DEAD):
    from urllib.parse import urlsplit

    from worker.deep.toolbox import Toolbox, ToolboxConfig
    from worker.safety.network import NetworkGuard

    guard = NetworkGuard(
        allowed_local={("127.0.0.1", urlsplit(site_url).port)}, target_url=f"{site_url}/"
    )
    page = context.new_page()
    page.set_viewport_size(DESKTOP)
    box = Toolbox(page, guard, ToolboxConfig(target_url=f"{site_url}{path}"))
    box.start()
    return box


def _dead_controls(pages):
    from worker.findings import findings_from_pages

    return [b for b in findings_from_pages(pages) if b.evidence.get("check") == "dead-control"]


def test_scrolling_is_done_with_the_mouse_wheel(context, site_url):
    from worker.dead_clicks import scroll_like_a_visitor

    page = context.new_page()
    page.set_viewport_size(DESKTOP)
    page.goto(f"{site_url}{DEAD}")
    scroll_like_a_visitor(page, 900)
    assert page.evaluate("() => window.wheelEvents") > 0
    assert abs(page.evaluate("() => scrollY") - 900) < 2
    assert "hidden" in page.locator("#header").get_attribute("class")  # it saw a scroll down


def test_a_hide_on_scroll_header_is_reached_by_scrolling_up_and_is_no_finding(context, site_url):
    from worker.report import PageResult

    url = f"{site_url}{DEAD}"
    results = {r.name: r for r in cta_matrix(context, url, [DESKTOP])}
    assert set(results) == {"Home", "Pricing", "Blog"}
    pricing = results["Pricing"]
    positions = [t.position for t in pricing.trials]
    assert positions[0] == "top"
    assert "middle, after scrolling up" in positions and "bottom, after scrolling up" in positions
    assert all(t.effects and t.on_target for t in pricing.trials)
    assert not any(r.state_dependent for r in results.values())

    page = PageResult(url=url, status=200, dead_clicks=list(results.values()))
    bugs = _dead_controls([page])
    assert [b.evidence["control"] for b in bugs] == ["Blog"]  # dead at every position
    assert bugs[0].severity == "medium" and bugs[0].evidence["source"] == "matrix"
    assert not [b for b in bugs if b.evidence.get("check") == "dead-click"]


def test_deep_mode_flags_a_click_that_does_nothing_and_rechecks_it(context, site_url):
    from worker.dead_clicks import recheck_candidates

    box = _toolbox(context, site_url)
    url = box.page.url
    result = box.call("click", {"selector": "#learn-more"})
    assert not result.is_error and "Nothing happened within 2 s" in result.text
    [found] = box.pages[url].dead_clicks
    assert (found.name, found.source, found.rechecked) == ("Learn more", "agent", False)
    assert _dead_controls(list(box.pages.values())) == []  # a candidate isn't a finding

    box.call("click", {"selector": "#learn-more"})  # clicked again: still one candidate
    assert len(box.pages[url].dead_clicks) == 1

    assert recheck_candidates(context, box.pages.values()) == 1
    [found] = box.pages[url].dead_clicks
    assert found.rechecked and [t.position for t in found.trials] == ["agent", "recheck"]
    [bug] = _dead_controls(list(box.pages.values()))
    assert bug.title.startswith("'Learn more' does nothing when clicked")
    assert bug.evidence["source"] == "agent" and bug.severity == "medium"


@pytest.mark.parametrize(
    "selector",
    ["#focus-email", "#menu", "#faq-link", "#more", "#soon"],
    ids=["focus moves", "css hover menu", "hash link", "content added", "aria-disabled"],
)
def test_deep_mode_sees_quiet_effects(context, site_url, selector):
    box = _toolbox(context, site_url)
    result = box.call("click", {"selector": selector})
    assert "Nothing happened" not in result.text
    assert all(not p.dead_clicks for p in box.pages.values())


def test_a_page_scrolling_is_an_effect(context, site_url):
    box = _toolbox(context, site_url)
    box.page.evaluate("() => scrollTo(0, 1000)")
    box.page.wait_for_timeout(300)
    result = box.call("click", {"selector": "#back-to-top"})
    assert "Nothing happened" not in result.text
    assert box.page.evaluate("() => scrollY") == 0


def test_a_control_that_works_on_a_fresh_load_is_dropped(context, site_url):
    from worker.dead_clicks import recheck_candidates

    box = _toolbox(context, site_url)
    url = box.page.url
    box.call("click", {"selector": "#more"})  # shows the last item
    result = box.call("click", {"selector": "#more"})  # nothing left: does nothing
    assert "Nothing happened" in result.text and box.pages[url].dead_clicks
    recheck_candidates(context, box.pages.values())
    assert box.pages[url].dead_clicks == []  # works on a fresh load: not a dead button


def test_the_loop_files_a_click_that_does_nothing(context, site_url):
    from urllib.parse import urlsplit

    from worker.agent.loop import AgentConfig, AgentRun
    from worker.agent.observe import read_page
    from worker.agent.policy import Budget
    from worker.llm import FakeClient, ToolCall
    from worker.safety.network import NetworkGuard

    probe = context.new_page()
    probe.goto(f"{site_url}{DEAD}")
    ids = {e.name: e.id for e in read_page(probe).elements}
    probe.close()

    def click(name):
        return ToolCall("click", {"reasoning": "test", "element_id": ids[name]})

    finish = ToolCall("finish", {"reasoning": "test", "summary": ""})
    guard = NetworkGuard(
        allowed_local={("127.0.0.1", urlsplit(site_url).port)}, target_url=f"{site_url}/"
    )
    config = AgentConfig(
        target_url=f"{site_url}{DEAD}",
        mode="interactive",
        budget=Budget(max_steps=10, max_seconds=60, max_cost_usd=1.0),
    )
    llm = FakeClient(decisions=[click("Learn more"), click("Enter your email"), finish])
    result = AgentRun(context.new_page(), llm, guard, config).run()
    clicks = [c for p in result.pages.values() for c in p.dead_clicks]
    assert [c.name for c in clicks] == ["Learn more"]


def test_only_links_and_buttons_are_watched():
    from worker.dead_clicks import watched

    assert watched("button") and watched("link") and watched("menuitem")
    assert not watched("checkbox") and not watched("textbox") and not watched("generic")
    assert not watched("button", "file")


def test_the_finding_says_how_long_it_waited():
    from worker.dead_clicks import WATCH_MS
    from worker.findings import WATCH_SECONDS

    assert WATCH_SECONDS * 1000 == WATCH_MS


def test_a_dead_control_on_many_pages_is_one_finding():
    from worker.report import ClickTrial, DeadClick, PageResult

    def dead(rechecked=True):
        trial = ClickTrial(position="agent", scroll_y=0, viewport_width=1280, hit="button",
                           on_target=True)  # fmt: skip
        return DeadClick(name="Learn more", selector="#learn-more", source="agent",
                         rechecked=rechecked, trials=[trial])  # fmt: skip

    pages = [
        PageResult(url="http://x.test/a", status=200, dead_clicks=[dead()]),
        PageResult(url="http://x.test/b", status=200, dead_clicks=[dead()]),
        PageResult(url="http://x.test/c", status=200, dead_clicks=[dead(rechecked=False)]),
    ]
    [bug] = _dead_controls(pages)
    assert bug.evidence["pages"] == ["http://x.test/a", "http://x.test/b"]
    assert "2 pages" in bug.title


def test_dead_at_one_width_and_alive_at_another_names_the_dead_width():
    from worker.report import ClickTrial, DeadClick

    def trial(width, effects):
        return ClickTrial(position="top", scroll_y=0, viewport_width=width, hit="a",
                          on_target=True, effects=effects)  # fmt: skip

    click = DeadClick(name="Menu", selector="#m", trials=[trial(1280, ["url"]), trial(390, [])])
    assert click.dead_widths == [390] and not click.state_dependent


# --- A2 follow-up: the click point ---------------------------------------------------------------

WRAPPED = "/wrapped-links.html"
CENTRE_JS = """(el) => {
  const r = el.getBoundingClientRect();
  const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  return hit === el || el.contains(hit);
}"""


def test_a_wrapped_links_box_centre_lies_off_the_link(context, site_url):
    page = context.new_page()
    page.goto(f"{site_url}{WRAPPED}")
    for selector in ("#dead", "#story"):
        assert page.locator(selector).evaluate("(el) => el.getClientRects().length") == 2
        assert page.locator(selector).evaluate(CENTRE_JS) is False  # the fixture's premise


def test_a_wrapped_link_is_clicked_inside_its_first_line_box(context, site_url):
    from worker.dead_clicks import visible_point

    page = context.new_page()
    page.goto(f"{site_url}{WRAPPED}")
    link = page.locator("#dead")
    point = visible_point(link)
    assert point["on_target"] and "a 'go now'" in point["hit"]
    first = link.evaluate("(el) => { const q = el.getClientRects()[0]; return [q.top, q.bottom]; }")
    assert first[0] <= point["y"] <= first[1]


def test_the_matrix_reaches_wrapped_links(context, site_url):
    from worker.report import PageResult

    url = f"{site_url}{WRAPPED}"
    results = {r.name: r for r in cta_matrix(context, url, [DESKTOP])}
    assert all(t.on_target for r in results.values() for t in r.trials)
    assert results["read on now"].trials[0].effects  # it navigates
    bugs = _dead_controls([PageResult(url=url, status=200, dead_clicks=list(results.values()))])
    assert [b.evidence["control"] for b in bugs] == ["go now"]


def test_deep_mode_clicks_a_wrapped_link_and_watches_it(context, site_url):
    from urllib.parse import urlsplit

    from worker.deep.toolbox import Toolbox, ToolboxConfig
    from worker.safety.network import NetworkGuard

    guard = NetworkGuard(
        allowed_local={("127.0.0.1", urlsplit(site_url).port)}, target_url=f"{site_url}/"
    )
    page = context.new_page()
    page.set_viewport_size(DESKTOP)
    box = Toolbox(page, guard, ToolboxConfig(target_url=f"{site_url}{WRAPPED}"))
    box.start()
    url = box.page.url
    result = box.call("click", {"selector": "#dead"})
    assert not result.is_error and "lies on top" not in result.text
    assert "Nothing happened within 2 s" in result.text
    assert [c.name for c in box.pages[url].dead_clicks] == ["go now"]
    result = box.call("click", {"selector": "#story"})
    assert not result.is_error and "page=story" in box.page.url


# --- D152: only the link itself is pressed, never what covers it --------------------------------

COVERED = "/covered-cta.html"
NEVER_PRESSED = ["button", "hover", "handler", "frame", "refused", "component", "nested"]


@pytest.mark.parametrize("cover", NEVER_PRESSED)
def test_the_covers_really_send_when_pressed(context, site_url, received_posts, cover):
    page = context.new_page()  # the fixture's premise: without it the tests below prove nothing
    page.goto(f"{site_url}{COVERED}?cover={cover}")
    page.mouse.click(100, 32)
    for _ in range(30):
        if received_posts:
            break
        page.wait_for_timeout(100)
    assert received_posts == ["/sink/pressed"]


@pytest.mark.parametrize("cover", NEVER_PRESSED)
def test_what_covers_a_link_is_never_pressed(context, site_url, received_posts, cover):
    results = cta_matrix(context, f"{site_url}{COVERED}?cover={cover}", [DESKTOP])
    assert "About us" in [r.name for r in results]  # the link was looked at
    assert received_posts == []
    about = next(r for r in results if r.name == "About us")
    assert about.trials == []  # what a visitor gets there is unknown: no verdict


@pytest.mark.parametrize("cover", NEVER_PRESSED)
def test_a_cover_that_does_something_of_its_own_is_no_dead_link(
    context, site_url, received_posts, cover
):
    from worker.findings import findings_from_pages
    from worker.report import PageResult

    url = f"{site_url}{COVERED}?cover={cover}&late"
    results = cta_matrix(context, url, [DESKTOP])
    about = next(r for r in results if r.name == "About us")
    assert [t.position for t in about.trials] == ["top"] and about.trials[0].effects
    assert received_posts == []
    checks = {"dead-click", "dead-control"}
    bugs = findings_from_pages([PageResult(url=url, status=200, dead_clicks=results)])
    assert not [b for b in bugs if b.evidence.get("check") in checks]


def test_a_link_laid_over_the_link_is_followed(context, site_url):
    results = cta_matrix(context, f"{site_url}{COVERED}?cover=link&late", [DESKTOP])
    about = next(r for r in results if r.name == "About us")
    assert [t.position for t in about.trials] == ["top", "middle", "bottom"]
    assert all(t.effects and t.pressed for t in about.trials)
    assert not about.state_dependent


def test_an_inert_cover_is_reported_without_being_pressed(context, site_url):
    from worker.findings import findings_from_pages
    from worker.report import PageResult

    url = f"{site_url}/sticky-cta.html"
    results = cta_matrix(context, url, [DESKTOP])
    login = next(r for r in results if r.name == "Log in")
    assert {t.position: t.pressed for t in login.trials} == {
        "top": True, "middle": False, "bottom": False,
    }  # fmt: skip
    bugs = findings_from_pages([PageResult(url=url, status=200, dead_clicks=results)])
    bug = next(b for b in bugs if b.evidence.get("cta") == "Log in")
    assert "never reaches the link" in bug.actual and "wasn't pressed" in bug.actual


def test_a_passive_scan_never_presses_a_button_over_a_link(
    site_url, tmp_path, browser, received_posts
):
    from worker.config import Settings
    from worker.scan import passive_scan
    from worker.storage import LocalStorage

    settings = Settings(
        _env_file=None, dev_mode=True, data_dir=str(tmp_path), cta_matrix=True, max_pages=1,
        demo_url=site_url, clean_demo_url=site_url,
    )  # fmt: skip
    url = f"{site_url}{COVERED}?cover=button"
    report = passive_scan(url, settings, LocalStorage(tmp_path), "scan", browser=browser)
    assert [c.name for c in report.pages[0].dead_clicks] == ["About us"]
    assert received_posts == []


def test_a_recheck_never_presses_what_covers_the_control(context, site_url, received_posts):
    from worker.dead_clicks import candidate, recheck_candidates, visible_point
    from worker.report import PageResult

    tab = context.new_page()
    tab.set_viewport_size(DESKTOP)
    tab.goto(f"{site_url}{COVERED}")  # nothing on top yet
    click = candidate("About us", None, visible_point(tab.locator("#about")), tab)
    page = PageResult(url=f"{site_url}{COVERED}?cover=button", status=200, dead_clicks=[click])
    assert recheck_candidates(context, [page]) == 1
    assert received_posts == [] and page.dead_clicks == []


# --- D153: a control is pressed again only if it is still the same control ------------------------

MOVED = "/moved-control.html"


@pytest.mark.parametrize(
    ("kind", "selector"),
    [("name", "main > button"), ("icon", "main > button"), ("href", "main > a")],
)
def test_a_recheck_never_presses_another_control_in_the_same_place(
    context, site_url, received_posts, kind, selector
):
    from worker.dead_clicks import recheck_candidates

    box = _toolbox(context, site_url, f"{MOVED}?kind={kind}")
    url = box.page.url
    result = box.call("click", {"selector": selector})
    assert "Nothing happened" in result.text and len(box.pages[url].dead_clicks) == 1
    assert recheck_candidates(context, box.pages.values()) == 1
    assert received_posts == []  # another control is there now: not pressed
    assert box.pages[url].dead_clicks == []  # and the first one was never confirmed dead


def test_the_matrix_never_presses_another_link_in_the_same_place(context, site_url, received_posts):
    [cta] = cta_matrix(context, f"{site_url}{MOVED}?kind=header", [DESKTOP])
    assert cta.name == "About us" and cta.trials == []
    assert received_posts == []


@pytest.mark.parametrize("kind", ["name", "icon", "href", "header"])
def test_the_control_that_moved_in_really_sends(context, site_url, received_posts, kind):
    page = context.new_page()  # the fixture's premise
    for _ in range(2):
        page.goto(f"{site_url}{MOVED}?kind={kind}")
    box = page.locator("main button, main a").bounding_box()
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    for _ in range(30):
        if received_posts:
            break
        page.wait_for_timeout(100)
    assert received_posts == ["/sink/pressed"]
