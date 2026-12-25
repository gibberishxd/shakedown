"""A9 (D150): interaction hazards. A map that takes the mouse wheel and stops the page scrolling;
a control a floating element covers at every scroll position on a phone."""

from worker.findings import findings_from_pages
from worker.hazards import probe_covered_controls, probe_scroll_traps
from worker.report import PageResult

DESKTOP = {"width": 1280, "height": 700}
PHONE = {"width": 375, "height": 812}


def _open(context, url, size):
    page = context.new_page()
    page.set_viewport_size(size)
    page.goto(url)
    return page


def test_a_map_that_takes_the_wheel_is_a_scroll_trap(context, site_url):
    traps = probe_scroll_traps(_open(context, f"{site_url}/hazards.html", DESKTOP))
    assert [t["selector"] for t in traps] == ["#map"]  # not the list that scrolls itself
    [bug] = [b for b in findings_from_pages([PageResult(url=site_url, status=200,
                                                        scroll_traps=traps)])
             if b.evidence.get("check") == "scroll-trap"]  # fmt: skip
    assert bug.title.startswith("The page doesn't scroll when the mouse wheel is over the div")
    assert "Map of our offices" in bug.title and bug.severity == "low"


def test_a_map_that_zooms_only_with_ctrl_is_fine(context, site_url):
    assert probe_scroll_traps(_open(context, f"{site_url}/hazards.html?fixed", DESKTOP)) == []


def test_a_link_the_floating_button_always_covers_on_a_phone(context, site_url):
    saved = {}

    def save(png, label):
        saved[label] = png
        return f"shot-{label}"

    covered = probe_covered_controls(_open(context, f"{site_url}/hazards.html", PHONE), save)
    assert [(c["name"], c["cover"]["name"]) for c in covered] == [("Back to top", "Help")]
    assert covered[0]["screenshot"] == "shot-covered" and saved["covered"]
    page = PageResult(url=f"{site_url}/hazards.html", status=200, covered_controls=covered)
    [bug] = [b for b in findings_from_pages([page]) if b.evidence.get("check") == "covered-control"]
    assert (
        bug.title == "The floating 'Help' covers 'Back to top' on a phone (/hazards.html, 375 px)"
    )
    assert bug.severity == "medium" and bug.screenshot == "shot-covered"


def test_room_at_the_end_and_a_sticky_header_are_fine(context, site_url):
    assert probe_covered_controls(_open(context, f"{site_url}/hazards.html?fixed", PHONE)) == []
    # links pass under the sticky header while scrolling, and are clear lower on the screen
    assert probe_covered_controls(_open(context, f"{site_url}/sticky-cta.html?fixed", PHONE)) == []


def test_a_visit_runs_both_probes(context, site_url):
    from worker.browser import VisitOptions, visit_page

    options = VisitOptions(run_axe=False, check_layout=False, check_meta=False,
                           probe_scroll_shift=False)  # fmt: skip
    result, _ = visit_page(context, f"{site_url}/hazards.html", options)
    assert [t["selector"] for t in result.scroll_traps] == ["#map"]
    assert [c["name"] for c in result.covered_controls] == ["Back to top"]


def test_a_page_a_little_taller_than_the_screen_is_checked_at_its_end(context, site_url):
    # the clean shop's /login at 375 px: 66 px taller than the screen, the link clear only there
    page = _open(context, f"{site_url}/hazards.html?fixed", {"width": 375, "height": 812})
    page.evaluate(
        "() => { for (const s of document.querySelectorAll('section')) s.remove();"
        " Object.assign(document.body.style, {display: 'flex', flexDirection: 'column',"
        " minHeight: (innerHeight + 66) + 'px'});"
        " document.querySelector('footer').style.marginTop = 'auto'; }"
    )
    top = page.evaluate(
        "() => { const r = document.querySelector('#top').getBoundingClientRect();"
        " const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);"
        " return hit.id; }"
    )
    assert top == "help"  # covered at the top of the page: clear only at the end
    assert probe_covered_controls(page) == []
