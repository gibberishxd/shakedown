"""A4 (D147): menus whose labels don't match where they lead: a link named after a page that
leads to the home page, two labels in one menu that lead to the same page."""

from worker.findings import findings_from_pages
from worker.report import PageResult

SITE = "https://shop.test"


def _links(bugs):
    return [b for b in bugs if b.evidence.get("check") == "link-target"]


def test_a_visit_records_the_menus_and_the_main_heading(context, site_url):
    from worker.browser import VisitOptions, visit_page

    options = VisitOptions(run_axe=False, check_layout=False, check_meta=False,
                           probe_scroll_shift=False)  # fmt: skip
    result, _ = visit_page(context, f"{site_url}/menus.html", options)
    assert result.heading == "Our menus"
    links = {(link["area"], link["label"]): link for link in result.nav_links}
    assert links[("header", "Demo Shop")]["brand"] is True
    assert links[("navigation", "Shop")]["href"] == f"{site_url}/"
    assert links[("footer", "Help")]["href"] == f"{site_url}/help.html"  # the fragment dropped
    assert ("footer", "Hidden") not in links  # a visitor can't see it
    assert ("footer", "Back to top") not in links  # a place on this page, not another page


def _menus(help_heading: str = "Help center") -> list[PageResult]:
    def link(area, label, href, brand=False):
        return {"area": area, "label": label, "href": f"{SITE}{href}", "brand": brand}

    menus = PageResult(
        url=f"{SITE}/menus",
        status=200,
        nav_links=[
            link("header", "Demo Shop", "/", brand=True),
            link("navigation", "Shop", "/"),
            link("navigation", "Home", "/"),
            link("footer", "Shipping information", "/"),
            link("footer", "Contact", "/help"),
            link("footer", "Help", "/help"),
        ],
    )
    home = PageResult(url=f"{SITE}/", status=200, title="Demo Shop", heading="Shop")
    help_page = PageResult(url=f"{SITE}/help", status=200, title="Help", heading=help_heading)
    return [home, menus, help_page]


def test_a_page_name_that_leads_home_and_two_labels_for_one_page_are_findings():
    bugs = _links(findings_from_pages(_menus()))
    titles = sorted(b.title for b in bugs)
    assert titles == [
        "'Contact' and 'Help' in the footer both lead to /help (/menus)",
        "'Shipping information' in the footer leads to the home page (/menus)",
    ]
    assert all(b.severity == "low" and b.category == "content" for b in bugs)


def test_labels_that_name_their_page_are_fine():
    # "Shop" is what the home page calls itself, "Home" is home, the logo is the logo; and when
    # the help page is "Help and contact", both labels name it.
    bugs = _links(findings_from_pages(_menus(help_heading="Help and contact")))
    assert [b.evidence["labels"] for b in bugs] == [["Shipping information"]]


def test_a_site_wide_footer_is_one_finding():
    pages = _menus()
    other = pages[1].model_copy(update={"url": f"{SITE}/other"})
    bugs = _links(findings_from_pages([*pages, other]))
    home = [b for b in bugs if b.evidence["kind"] == "home"]
    assert len(home) == 1 and home[0].evidence["pages"] == [f"{SITE}/menus", f"{SITE}/other"]
    assert home[0].title.endswith("(2 pages)")
