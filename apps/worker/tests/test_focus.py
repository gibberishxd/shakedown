"""B3 (D151): the owner's focus, read as rules. What a focus forbids is the final send, never
visiting the screen: the agent still opens it, fills its fields and checks validation."""

from urllib.parse import urlsplit

import pytest

from worker.focus import focus_reason, guidance, parse_focus
from worker.safety.actions import ElementInfo


@pytest.mark.parametrize(
    ("text", "forbidden", "read_only"),
    [
        ("Never log in.", ["logging in"], False),
        ("Don't create an account; test the shop as a guest", ["creating an account"], False),
        ("Do not log in, and do not contact support", ["logging in", "sending messages"], False),
        ("read-only: this is a live site", None, True),  # every final send
        ("Focus on the checkout and the cart", [], False),
        ("Test the login page thoroughly", [], False),  # no prohibition
        ("never submit any form", ["submitting forms"], False),
        ("No payments or orders, please", ["paying or ordering"], False),
    ],
)
def test_what_a_focus_forbids(text, forbidden, read_only):
    focus = parse_focus(text)
    assert focus.read_only is read_only
    if forbidden is None:
        assert len(focus.forbidden) == 7
    else:
        assert focus.forbidden == forbidden


def test_no_focus_is_no_rules():
    assert parse_focus(None) is None and parse_focus("  ") is None
    assert guidance(None) == ""


@pytest.mark.parametrize("text", ["never log in", "don't create an account", "read-only"])
def test_the_guidance_says_to_open_the_screen_and_not_send(text):
    words = guidance(parse_focus(text))
    assert text in words
    assert "FINAL SEND" in words and "never visiting the screen" in words
    assert "Still open those screens" in words and "validation" in words


def _button(name, **fields):
    return ElementInfo(role="button", name=name, tag="button", **fields)


def test_only_the_final_send_is_refused():
    never_log_in = parse_focus("never log in")
    link = ElementInfo(role="link", name="Log in", tag="a", href="https://a.test/login")
    assert focus_reason(link, never_log_in) is None  # opening the screen is the job
    submit = _button("Log in", input_type="submit", form_action="https://a.test/session")
    assert "the owner's focus forbids logging in" in focus_reason(submit, never_log_in)
    assert focus_reason(_button("Show password", input_type="button"), never_log_in) is None

    forms = parse_focus("never submit any form")
    assert focus_reason(_button("Apply", input_type="submit", form_action="x"), forms)
    assert focus_reason(_button("Apply", input_type="button"), forms) is None  # no form sent

    live = parse_focus("read-only, live site")
    assert focus_reason(_button("Start exchange"), live)
    assert focus_reason(_button("Select asset"), live) is None


def test_deep_mode_opens_the_login_screen_and_checks_it_but_never_sends(context, site_url):
    from worker.deep.toolbox import Toolbox, ToolboxConfig
    from worker.safety.network import NetworkGuard

    guard = NetworkGuard(
        allowed_local={("127.0.0.1", urlsplit(site_url).port)}, target_url=f"{site_url}/"
    )
    config = ToolboxConfig(target_url=f"{site_url}/fields.html", focus="Never log in.")
    box = Toolbox(context.new_page(), guard, config)
    box.start()
    typed = box.call("type", {"selector": "#city", "text": "Tbilisi"})
    assert not typed.is_error  # filling fields is fine
    sent = box.call("click", {"selector": "button[type=submit]"})
    assert sent.is_error and "the owner's focus forbids logging in" in sent.text
    assert sent.action.blocked


def test_deep_mode_gets_the_focus_and_how_to_read_it():
    from worker.deep.sdk_driver import system_prompt

    assert "THE OWNER'S FOCUS" not in system_prompt(None)
    prompt = system_prompt("Never log in.")
    assert "Never log in." in prompt and "Never press the final button for: logging in." in prompt


def test_the_checklist_has_the_new_techniques():
    from worker.deep.checklist import checklist_text

    text = checklist_text()
    for phrase in (
        "values that don't exist",
        "deep links to records that don't exist",
        "very large and very small amounts",
        "what is shown explains it",
        "switch language on every screen",
        "repeat the key screens and flows at phone width",
        "forbids its final send only",
    ):
        assert phrase in text, phrase
