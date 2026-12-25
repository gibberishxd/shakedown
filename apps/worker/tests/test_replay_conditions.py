"""B2: replay restores the conditions a report was made in before judging it: where the page
was scrolled (with the wheel, like a visitor), a visitor's click on the action under test,
typing key by key. A replay that couldn't reach the element says so, never "fixed"."""

from worker.llm import FakeClient
from worker.verify import ReplayStep, replay, verify_bug

LOG_IN = {"role": "link", "name": "Log in", "css": "header > a:nth-of-type(2)"}
NEVER_REACHED = (
    "error: the click never reached it: span 'Log in' lies on top of it and takes the click"
)


def _log_in_report(context, url: str):
    """Deep mode's report of planted bug 15's kind: scrolled 900 px, its click on Log in was
    refused (something lay on top), "Log in does nothing once the page is scrolled"."""
    llm = FakeClient()
    step = ReplayStep("click", {"result": NEVER_REACHED, "scroll_y": 900}, LOG_IN, url)
    verdict = verify_bug(
        context,
        llm,
        url,
        [step],
        "'Log in' does nothing once the page is scrolled",
        "Log in opens the sign-in page",
        "Nothing happens when Log in is clicked",
    )
    return verdict, llm


def test_a_dead_click_once_scrolled_is_reproduced_where_the_agent_was(context, site_url):
    verdict, llm = _log_in_report(context, f"{site_url}/sticky-cta.html")
    assert verdict.reproduced and llm.calls == []  # measured: nothing changed
    assert "the click landed on span 'Log in'" in verdict.diff["summary"]


def test_the_same_report_on_the_fixed_page_is_not_reproduced(context, site_url):
    verdict, _ = _log_in_report(context, f"{site_url}/sticky-cta.html?fixed")
    assert not verdict.reproduced and verdict.replayed
    assert "landed on" not in verdict.diff["summary"]


def test_a_control_lying_on_top_is_never_clicked_in_its_place(context, site_url):
    url = f"{site_url}/covered-control.html"
    pricing = {"role": "link", "name": "Pricing", "css": "#pricing"}
    verdict = verify_bug(
        context, FakeClient(), url, [ReplayStep("click", {}, pricing, url)], "Pricing does nothing",
        None, None,
    )  # fmt: skip
    assert not verdict.replayed and verdict.failure["kind"] == "covered"
    assert verdict.reason.startswith('not reproduced: couldn\'t reach link "Pricing"')
    assert "button 'Chat'" in verdict.reason


def test_a_scroll_step_is_replayed_with_the_mouse_wheel(context, site_url):
    page = context.new_page()
    page.set_viewport_size({"width": 1280, "height": 700})
    url = f"{site_url}/dead-controls.html"
    replay(page, url, [ReplayStep("scroll", {"direction": "down", "pixels": 600}, None, url)])
    assert page.evaluate("() => window.wheelEvents") > 0
    assert abs(page.evaluate("() => scrollY") - 600) < 2
    assert "hidden" in page.locator("#header").get_attribute("class")  # it saw a scroll down


def test_a_refused_click_before_the_action_under_test_is_skipped(context, site_url):
    page = context.new_page()
    url = f"{site_url}/form.html"
    refused = ReplayStep(
        "click", {"result": NEVER_REACHED}, {"role": "button", "name": "Gone"}, url
    )
    typed = ReplayStep("type", {"text": "Ada"}, {"role": "textbox", "name": "Name"}, url)
    replay(page, url, [refused, typed])  # no "element not found" for the refused click
    assert page.get_by_role("textbox", name="Name").input_value() == "Ada"


def _typing_report(context, url: str) -> str:
    llm = FakeClient()
    amount = {"role": "textbox", "name": "Amount", "css": "#amount"}
    verify_bug(
        context,
        llm,
        url,
        [ReplayStep("type", {"text": "1250"}, amount, url)],
        "Typing an amount moves the page sideways",
        "The page stays put",
        "The content shifts to the left after typing",
        viewport="375x812",
    )
    return llm.calls[0]["prompt"]


def test_typing_is_replayed_key_by_key_and_a_box_left_shifted_is_measured(context, site_url):
    prompt = _typing_report(context, f"{site_url}/scroll-shift.html")
    assert "after typing, " in prompt and "px sideways" in prompt
    fixed = _typing_report(context, f"{site_url}/scroll-shift.html?fixed")
    assert "after typing, " not in fixed


def test_typing_keeps_the_focus_in_the_field(context, site_url):
    page = context.new_page()
    url = f"{site_url}/form.html"
    replay(
        page, url, [ReplayStep("type", {"text": "Ada"}, {"role": "textbox", "name": "Name"}, url)]
    )
    assert page.evaluate("() => document.activeElement.getAttribute('aria-label') "
                         "|| document.activeElement.id || document.activeElement.name")  # fmt: skip
