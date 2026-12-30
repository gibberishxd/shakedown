"""A8 (D149): after typing into a visible field, the agent is told when the value didn't change
("this input did not accept typing (value still '')"). What it means is the agent's call."""

from urllib.parse import urlsplit

from worker.typed_value import refused, refused_by_error

TYPING = "/typing.html"


def test_refused_only_when_the_value_stayed_as_it_was():
    assert refused("", "", "250") == "this input did not accept typing (value still '')"
    assert refused("1.00", "1.00", "2") == "this input did not accept typing (value still '1.00')"
    assert refused("", "250", "250") is None
    assert refused("", "555 123 4", "5551234") is None  # formatted by the page: accepted
    assert refused("", "", "") is None  # nothing typed
    assert refused(None, None, "x") is None  # can't be read
    assert refused("abc", "abc", "abc") is None  # it already said that


def test_an_error_on_a_read_only_field_says_so():
    error = Exception("Timeout 5000ms exceeded.\n - element is not editable")
    assert refused_by_error(error, "1.00") == (
        "this input did not accept typing: it is read-only or disabled (value still '1.00')"
    )
    assert refused_by_error(Exception("Timeout 5000ms exceeded."), "1.00") is None


def _toolbox(context, site_url):
    from worker.deep.toolbox import Toolbox, ToolboxConfig
    from worker.safety.network import NetworkGuard

    guard = NetworkGuard(
        allowed_local={("127.0.0.1", urlsplit(site_url).port)}, target_url=f"{site_url}/"
    )
    box = Toolbox(context.new_page(), guard, ToolboxConfig(target_url=f"{site_url}{TYPING}"))
    box.start()
    return box


def test_deep_mode_says_when_a_field_ignored_typing(context, site_url):
    box = _toolbox(context, site_url)
    ignored = box.call("type", {"selector": "#amount", "text": "250"})
    assert not ignored.is_error
    assert "this input did not accept typing (value still '')" in ignored.text
    for selector, text in (("#note", "hello"), ("#phone", "5551234")):
        assert "did not accept" not in box.call("type", {"selector": selector, "text": text}).text
    box.call("select", {"selector": "#asset", "option": "BTC"})
    assert "did not accept" not in box.call("type", {"selector": "#amount", "text": "250"}).text


def test_deep_mode_says_when_a_field_is_read_only(context, site_url):
    box = _toolbox(context, site_url)
    result = box.call("type", {"selector": "#rate", "text": "2"})
    assert result.is_error
    assert "this input did not accept typing: it is read-only or disabled (value still '1.00')" in (
        result.text
    )


def test_the_loop_says_when_a_field_ignored_typing(context, site_url):
    from worker.agent.loop import AgentConfig, AgentRun
    from worker.agent.observe import read_page
    from worker.agent.policy import Budget
    from worker.llm import FakeClient, ToolCall
    from worker.safety.network import NetworkGuard

    probe = context.new_page()
    probe.goto(f"{site_url}{TYPING}")
    ids = {e.name: e.id for e in read_page(probe).elements}
    probe.close()

    def call(name, **args):
        return ToolCall(name, {"reasoning": "test", **args})

    llm = FakeClient(
        decisions=[
            call("type", element_id=ids["Amount"], text="250"),
            call("type", element_id=ids["Note"], text="hello"),
            call("finish", summary="done"),
        ]
    )
    guard = NetworkGuard(
        allowed_local={("127.0.0.1", urlsplit(site_url).port)}, target_url=f"{site_url}/"
    )
    budget = Budget(max_steps=10, max_seconds=60, max_cost_usd=1.0)
    config = AgentConfig(target_url=f"{site_url}{TYPING}", mode="interactive", budget=budget)
    result = AgentRun(context.new_page(), llm, guard, config).run()
    amount, note = result.steps[0], result.steps[1]
    assert "this input did not accept typing (value still '')" in amount.result
    assert "did not accept" not in note.result
