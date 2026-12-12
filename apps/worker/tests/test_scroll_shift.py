"""A1: content that shifts sideways inside an overflow: hidden container when a field gets
focus, and stays shifted (nobody can scroll a hidden-overflow box back)."""

from urllib.parse import urlsplit

import pytest

from worker.deep.toolbox import Toolbox, ToolboxConfig
from worker.safety.network import NetworkGuard
from worker.scroll_shift import current_shifts, probe_scroll_shift

PHONE = {"width": 390, "height": 844}
DESKTOP = {"width": 1280, "height": 800}


@pytest.fixture
def toolbox(context, site_url):
    guard = NetworkGuard(
        allowed_local={("127.0.0.1", urlsplit(site_url).port)}, target_url=f"{site_url}/"
    )

    def make(path):
        page = context.new_page()
        box = Toolbox(page, guard, ToolboxConfig(target_url=f"{site_url}{path}"))
        box.start()
        return box, page

    return make


def open_page(context, site_url, query="", size=PHONE):
    page = context.new_page()
    page.set_viewport_size(size)
    page.goto(f"{site_url}/scroll-shift.html{query}")
    return page


def test_focusing_a_field_that_shifts_its_hidden_overflow_container_is_found(context, site_url):
    page = open_page(context, site_url)
    [shift] = probe_scroll_shift(page)
    assert shift.container == "body > div"  # the page-wide wrapper
    assert shift.field.endswith("#amount")
    assert shift.shift_px > 50  # ~80 px at 390 px
    assert shift.scroll_width > shift.client_width
    assert shift.stays_after_blur is True
    assert shift.viewport_width == 390
    assert shift.page_level is True  # the wrapper is as wide as the screen
    assert shift.culprit and shift.culprit["past_px"] > 0
    # The probe puts the page back as it found it.
    assert page.evaluate("document.querySelector('.main').scrollLeft") == 0
    assert page.evaluate("document.activeElement === document.body")


def test_the_same_page_with_overflow_x_clip_is_quiet(context, site_url):
    assert probe_scroll_shift(open_page(context, site_url, "?fixed")) == []


def test_a_wide_screen_where_nothing_overflows_is_quiet(context, site_url):
    assert probe_scroll_shift(open_page(context, site_url, size=DESKTOP)) == []


def test_a_shift_left_by_an_action_is_seen_without_probing(context, site_url):
    page = open_page(context, site_url)
    assert current_shifts(page) == []
    page.focus("#amount")
    page.keyboard.type("0.05")
    [shift] = current_shifts(page)
    assert shift.shift_px > 50 and shift.field is None  # not probed: the page was like this


@pytest.mark.parametrize("query", ["", "?fixed"])
def test_the_probe_types_nothing(context, site_url, query):
    page = open_page(context, site_url, query)
    probe_scroll_shift(page)
    assert page.input_value("#amount") == ""


# --- in a page visit, as findings, and in deep mode's tools -------------------------------------


def test_a_page_visit_probes_the_phone_size_and_keeps_before_and_after_screenshots(
    context, site_url
):
    from worker.browser import VisitOptions, visit_page

    saved = []

    def save(png: bytes, label: str) -> str:
        saved.append(label)
        return f"ref-{label}-{len(saved)}"

    result, _ = visit_page(
        context, f"{site_url}/scroll-shift.html", VisitOptions(save_evidence=save)
    )
    widths = [s.viewport_width for s in result.scroll_shifts]
    assert widths == [375]  # quiet at 1280 and 768 (nothing overflows the row there)
    [shift] = result.scroll_shifts
    assert shift.before_screenshot.startswith("ref-shift-before")
    assert shift.after_screenshot.startswith("ref-shift-after")


def test_the_fixed_page_gives_no_scroll_shift_at_any_size(context, site_url):
    from worker.browser import visit_page

    result, _ = visit_page(context, f"{site_url}/scroll-shift.html?fixed")
    assert result.scroll_shifts == []


def test_a_whole_page_shift_on_a_phone_is_a_high_finding_with_the_fix(context, site_url):
    from worker.browser import visit_page
    from worker.findings import findings_from_pages

    result, _ = visit_page(context, f"{site_url}/scroll-shift.html")
    [bug] = [b for b in findings_from_pages([result]) if b.evidence.get("check") == "scroll-shift"]
    assert bug.severity == "high" and bug.category == "layout"
    assert bug.title.startswith("The page shifts") and "/scroll-shift.html" in bug.title
    assert "overflow-x: clip" in bug.evidence["suggested_fix"]
    assert bug.evidence["viewport_widths"] == [375] and bug.evidence["stays_after_blur"] is True
    assert "can't scroll it back" in bug.actual


def test_a_shift_inside_a_card_is_medium():
    from worker.findings import findings_from_pages
    from worker.report import PageResult, ScrollShift

    card = ScrollShift(
        container="main > section", shift_px=65, scroll_width=927, client_width=862,
        viewport_width=1024, page_level=False, field="#amount", stays_after_blur=True,
    )  # fmt: skip
    page = PageResult(url="http://x.test/", status=200, scroll_shifts=[card])
    [bug] = findings_from_pages([page])
    assert bug.severity == "medium" and bug.title.startswith("Content of main > section")


def test_deep_mode_notices_a_shift_left_by_typing_and_records_it(toolbox):
    box, page = toolbox("/scroll-shift.html")
    page.set_viewport_size(PHONE)
    result = box.call("type", {"selector": "#amount", "text": "0.05"})
    assert "scrolled" in result.text and "sideways" in result.text
    [shift] = box.pages[page.url].scroll_shifts
    assert shift.shift_px > 50


def test_deep_mode_check_layout_includes_the_focus_probe(toolbox):
    box, page = toolbox("/scroll-shift.html")
    page.set_viewport_size(PHONE)
    result = box.call("check_layout", {})
    assert "scroll-shift" in result.data["problems"]
    assert result.data["scroll_shifts"][0]["field"].endswith("#amount")


def test_the_same_box_shifting_on_several_pages_is_one_finding():
    from worker.findings import findings_from_pages
    from worker.report import PageResult, ScrollShift

    def page(path):
        shift = ScrollShift(
            container="main > div", shift_px=37, scroll_width=624, client_width=343,
            viewport_width=375, page_level=False, field="#quantity", stays_after_blur=True,
        )  # fmt: skip
        return PageResult(url=f"http://x.test{path}", status=200, scroll_shifts=[shift])

    [bug] = findings_from_pages([page("/products/1"), page("/products/2")])
    assert bug.evidence["pages"] == ["http://x.test/products/1", "http://x.test/products/2"]
    assert bug.title.endswith("on /products/1 (and 1 more page(s))")
