"""B1: a finding's screenshot shows the bug.

A screenshot of the page in general often didn't show what a report was about: deep mode's
report took the model's latest screenshot (another part of the page, before the click), and
deterministic findings had none. Here, the picture is taken where the problem was seen: at that
screen size and scroll position, with the state the probe or the agent had built (a typed value,
an open menu), and the element involved outlined.

The outline is drawn on the image afterwards (Pillow), never on the page: adding nodes to the
page would trigger its own observers, and ours (`dead_clicks.ClickWatch`).
"""

import io
from collections.abc import Callable
from dataclasses import dataclass

from PIL import Image, ImageDraw
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Locator, Page

RED = (220, 38, 38)  # the element the finding is about
ORANGE = (234, 140, 0)  # what lies on top of it, when something does
OUTLINE_PX = 3
PAD_PX = 3
COVER_PAD_PX = 8
MAX_SHOTS_PER_PAGE = 8  # element pictures per page visit (accessibility rules, layout problems)

# (image, label) -> storage reference
Save = Callable[[bytes, str], str]


@dataclass
class Box:
    x: float
    y: float
    width: float
    height: float
    color: tuple[int, int, int] = RED
    # A cover often lies exactly on the element: its outline is drawn further out, so both show.
    pad: float = PAD_PX


def box_of(locator: Locator, color: tuple[int, int, int] = RED) -> Box | None:
    """The element's box in viewport pixels, None when it has none or isn't on the screen."""
    try:
        found = locator.bounding_box()
    except PlaywrightError:
        return None
    if not found or found["width"] < 1 or found["height"] < 1:
        return None
    return Box(found["x"], found["y"], found["width"], found["height"], color)


def outlined(png: bytes, boxes: list[Box], css_width: int, fmt: str = "PNG", quality: int = 80,
             max_width: int | None = None) -> bytes:  # fmt: skip
    """The screenshot with each box outlined. `css_width`: the viewport's width in CSS pixels
    (the image may be wider on a high-density screen)."""
    image = Image.open(io.BytesIO(png)).convert("RGB")
    scale = image.width / css_width if css_width else 1.0
    draw = ImageDraw.Draw(image)
    for box in boxes:
        left = max((box.x - box.pad) * scale, 0)
        top = max((box.y - box.pad) * scale, 0)
        right = min((box.x + box.width + box.pad) * scale, image.width - 1)
        bottom = min((box.y + box.height + box.pad) * scale, image.height - 1)
        if right <= left or bottom <= top:
            continue
        draw.rectangle([left, top, right, bottom], outline=box.color, width=OUTLINE_PX)
    if max_width and image.width > max_width:
        image = image.resize((max_width, round(image.height * max_width / image.width)))
    out = io.BytesIO()
    if fmt == "JPEG":
        image.save(out, "JPEG", quality=quality)
    else:
        image.save(out, "PNG")
    return out.getvalue()


def evidence_shot(page: Page, boxes: list[Box], fmt: str = "PNG", quality: int = 80,
                  max_width: int | None = None) -> bytes | None:  # fmt: skip
    """The screen as it is now (password fields masked), the boxes outlined."""
    try:
        png = page.screenshot(mask=[page.locator("input[type=password]")])
    except PlaywrightError:
        return None
    width = (page.viewport_size or {}).get("width") or 0
    return outlined(png, boxes, width, fmt, quality, max_width)


def element_shot(page: Page, selector: str, fmt: str = "PNG") -> bytes | None:
    """The element scrolled into view and outlined (deterministic checks at a page visit)."""
    locator = page.locator(selector).first
    try:
        if locator.count() == 0:
            return None
        locator.scroll_into_view_if_needed(timeout=2000)
    except PlaywrightError:
        return None
    box = box_of(locator)
    return evidence_shot(page, [box] if box else [], fmt)
