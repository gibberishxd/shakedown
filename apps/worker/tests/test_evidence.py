"""B1: a finding's screenshot shows the bug: taken where it was seen (that screen size, scroll
position and state), the element involved outlined; a deterministic finding gets its probe's
own picture, never a later page view."""

import io
from types import SimpleNamespace
from unittest.mock import MagicMock

from PIL import Image

from worker.evidence import ORANGE, RED, Box, outlined

DESKTOP = {"width": 1280, "height": 700}


def _png(width: int, height: int) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (width, height), "white").save(out, "PNG")
    return out.getvalue()


def _pixel(image_bytes: bytes, x: int, y: int) -> tuple[int, int, int]:
    return Image.open(io.BytesIO(image_bytes)).convert("RGB").getpixel((x, y))


def _has(image: Image.Image, color: tuple[int, int, int], tolerance: int = 40) -> bool:
    """Is this colour in the picture (near enough: JPEG shifts colours a little)?"""
    return any(
        all(abs(a - b) <= tolerance for a, b in zip(pixel, color, strict=True))
        for _, pixel in image.getcolors(maxcolors=1 << 24)
    )


def _saver(saved: dict):
    def save(image: bytes, label: str) -> str:
        key = f"shot-{len(saved) + 1}-{label}"
        saved[key] = image
        return key

    return save


def test_the_outline_is_drawn_around_the_box_at_the_screens_density():
    image = outlined(_png(200, 100), [Box(20, 10, 40, 20)], css_width=100)  # 2x density
    assert _pixel(image, 34, 34) == RED  # the box's left edge, 3 px outside, at 2x
    assert _pixel(image, 80, 40) == (255, 255, 255)  # inside it: untouched
    covered = outlined(_png(100, 50), [Box(10, 10, 20, 10, ORANGE)], css_width=100)
    assert _pixel(covered, 7, 15) == ORANGE


def test_a_dead_click_is_pictured_where_it_happened_and_the_finding_uses_it(context, site_url):
    from worker.dead_clicks import cta_matrix
    from worker.findings import findings_from_pages
    from worker.report import PageResult

    saved: dict = {}
    url = f"{site_url}/sticky-cta.html"
    results = cta_matrix(context, url, [DESKTOP], save=_saver(saved))
    log_in = next(r for r in results if r.name == "Log in")
    dead = [t for t in log_in.trials if not t.effects]
    alive = [t for t in log_in.trials if t.effects]
    assert dead and all(t.screenshot in saved for t in dead)
    assert all(t.screenshot is None for t in alive)  # only clicks that did nothing
    first = dead[0]
    assert first.scroll_y > 0  # pictured scrolled, where it is dead
    image = Image.open(io.BytesIO(saved[first.screenshot])).convert("RGB")
    assert image.size == (DESKTOP["width"], DESKTOP["height"])  # the screen, not the page
    assert _has(image, RED) and _has(image, ORANGE)  # the link and what covers it

    [bug] = [
        b
        for b in findings_from_pages([PageResult(url=url, status=200, dead_clicks=results)])
        if b.evidence.get("check") == "dead-click" and b.evidence["cta"] == "Log in"
    ]
    assert bug.screenshot == first.screenshot  # at the width the title names
    assert f"{first.viewport_width} px" in bug.title


def test_a_visit_pictures_each_findings_element(context, site_url):
    from worker.browser import VisitOptions, visit_page
    from worker.findings import findings_from_pages

    saved: dict = {}
    page_shots: list[str] = []

    def save_page(png: bytes, url: str) -> str:
        page_shots.append("page")
        return "page-shot"

    options = VisitOptions(
        save_screenshot=save_page, save_evidence=_saver(saved), probe_scroll_shift=False
    )
    result, _ = visit_page(context, f"{site_url}/layout.html", options)
    assert result.evidence_shots and set(result.evidence_shots.values()) <= set(saved)
    bugs = findings_from_pages([result])
    layout = [b for b in bugs if b.category == "layout"]
    assert layout and all(b.screenshot == result.evidence_shots[f"layout:{b.evidence['check']}"]
                          for b in layout)  # fmt: skip
    for bug in bugs:
        assert bug.screenshot in saved or bug.screenshot == "page-shot"  # this visit's own


def test_a_finding_without_a_picture_of_its_own_gets_its_visits_page_view():
    from worker.findings import findings_from_pages
    from worker.report import ConsoleError, PageResult

    page = PageResult(
        url="https://shop.test/a",
        status=200,
        screenshot="visit-a",
        console_errors=[ConsoleError(kind="console", text="boom")],
    )
    [bug] = findings_from_pages([page])
    assert bug.screenshot == "visit-a"


def _toolbox(context, site_url, path):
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


def test_deep_mode_pictures_each_action_with_its_element_outlined(context, site_url):
    box = _toolbox(context, site_url, "/dead-controls.html")
    result = box.call("click", {"selector": "#learn-more"})
    assert result.action.evidence and result.action.scroll_y == 0
    image = Image.open(io.BytesIO(result.action.evidence)).convert("RGB")
    assert _has(image, RED)
    looked = box.call("visible_text", {})
    assert looked.action.evidence is None  # reading the page isn't an action


def test_deep_mode_pictures_a_click_that_never_reached_its_element(context, site_url):
    box = _toolbox(context, site_url, "/sticky-cta.html")
    box.page.evaluate("() => window.scrollTo(0, 900)")
    box.page.wait_for_timeout(300)
    result = box.call("click", {"selector": "header > a:nth-of-type(2)"})
    assert result.is_error and result.action.evidence
    assert result.action.scroll_y >= 890  # where the agent was
    image = Image.open(io.BytesIO(result.action.evidence)).convert("RGB")
    assert _has(image, RED) and _has(image, ORANGE)


def test_deep_mode_scrolls_with_the_mouse_wheel(context, site_url):
    box = _toolbox(context, site_url, "/dead-controls.html")
    box.call("scroll", {"direction": "down", "pixels": 600})
    assert box.page.evaluate("() => window.wheelEvents") > 0
    assert abs(box.page.evaluate("() => scrollY") - 600) < 2
    assert "hidden" in box.page.locator("#header").get_attribute("class")


def test_a_deep_report_gets_the_picture_of_its_last_action(tmp_path):
    from worker.deep.run import DbRecorder
    from worker.deep.toolbox import Action, ToolResult
    from worker.storage import LocalStorage

    run = SimpleNamespace(id="run1", step_count=0, coverage=None)
    recorder = DbRecorder(MagicMock(), run, LocalStorage(tmp_path), first_step=1)

    def step(n: int, tool: str, image: bytes | None = None, evidence: bytes | None = None):
        action = Action(tool=tool, args={}, url="https://shop.test/", viewport="1280x700",
                        image=image, evidence=evidence)  # fmt: skip
        recorder.on_step(n, action, ToolResult("ok", action=action))

    step(1, "screenshot", image=b"model-look")
    step(2, "click", evidence=b"after-click")
    step(3, "visible_text")
    picture = recorder._screenshot_for([2, 3])
    assert picture.endswith("deep-0002-evidence.jpg")
    assert (tmp_path / "run1" / "deep-0002-evidence.jpg").read_bytes() == b"after-click"
    step(4, "screenshot", image=b"model-look-after")
    assert recorder._screenshot_for([2, 4]).endswith("deep-0004.jpg")  # the model looked later
