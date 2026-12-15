"""A whole passive run through the queue: real browser, real database, FakeClient for the model."""

import json

import pytest

from worker.config import Settings
from worker.db.models import Bug, Run, RunStatus, Step
from worker.execute import make_execute
from worker.llm import FakeClient, ToolCall
from worker.review import parse_issues
from worker.runner import process_next
from worker.storage import LocalStorage


@pytest.fixture
def settings(site_url, tmp_path):
    # The test site plays the demo shop: dev mode lets the guard allow it on localhost.
    return Settings(
        _env_file=None,
        demo_url=site_url,
        clean_demo_url=site_url,
        dev_mode=True,
        review_pages=1,
        data_dir=str(tmp_path),
    )


def queue_run(sessions, workspace, url) -> Run:
    with sessions() as session:
        run = Run(workspace_id=workspace.id, target_url=url, mode="passive")
        session.add(run)
        session.commit()
        return run


def test_passive_run_writes_steps_bugs_and_cost(
    sessions, workspace, settings, site_url, tmp_path, browser
):
    run = queue_run(sessions, workspace, f"{site_url}/problems.html")
    issue = [{"title": "Price shows NaN", "severity": "high", "expected": "$5", "actual": "$NaN"}]
    # Answers in order: the desktop screenshot review, the phone-width review (nothing more),
    # dedup (nothing to merge), then the replay that confirms the bug.
    llm = FakeClient(
        texts=[
            json.dumps(issue),
            "[]",
            '{"duplicates": []}',
            '{"reproduced": true, "reason": "NaN is shown"}',
        ]
    )

    process_next(sessions, llm, make_execute(settings, LocalStorage(tmp_path), browser))

    with sessions() as session:
        stored = session.get(Run, run.id)
        assert stored.status == RunStatus.DONE, stored.error
        steps = session.query(Step).filter_by(run_id=run.id).order_by(Step.index).all()
        bugs = session.query(Bug).filter_by(run_id=run.id).all()

    assert [s.action for s in steps][:2] == ["visit", "visit"]  # problems.html, then its links
    assert [s.action for s in steps if s.action != "visit"] == [
        "review_screenshot",
        "review_screenshot",
        "dedupe",  # before replay: a restated finding is merged, not replayed
        "verify_bug",
    ]
    assert stored.pages_visited >= 2
    assert stored.step_count == len(steps)
    assert (tmp_path / steps[0].screenshot).exists()

    categories = {b.category for b in bugs}
    assert {"console-error", "network", "broken-link", "accessibility", "visual"} <= categories
    visual = next(b for b in bugs if b.category == "visual")
    assert visual.status == "confirmed" and visual.source == "agent"
    assert visual.evidence["replay"] == "NaN is shown"
    assert stored.summary["bugs"] == len(bugs)
    assert stored.summary["verification"]["confirmed"] == 1


def test_private_target_is_refused(sessions, workspace, settings, browser):
    run = queue_run(sessions, workspace, "http://10.1.2.3/")
    execute = make_execute(settings, LocalStorage(settings.data_path()), browser)
    process_next(sessions, FakeClient(), execute)
    with sessions() as session:
        stored = session.get(Run, run.id)
    assert stored.status == RunStatus.FAILED
    assert "not allowed" in stored.error


def test_parse_issues_ignores_prose_and_bad_json():
    assert parse_issues("No problems found.") == []
    assert parse_issues("[not json]") == []
    assert parse_issues('Here: [{"title": "x", "severity": "low"}]') == [
        {"title": "x", "severity": "low"}
    ]


def test_interactive_run_records_agent_steps_bugs_and_cost(
    sessions, workspace, settings, site_url, tmp_path, browser
):
    from worker.llm import ToolCall

    with sessions() as session:
        run = Run(workspace_id=workspace.id, target_url=f"{site_url}/form.html", mode="interactive")
        session.add(run)
        session.commit()
    llm = FakeClient(
        decisions=[
            ToolCall("type", {"element_id": 1, "text": "Test User", "reasoning": "fill the name"}),
            # Blocked. (A deny-list click wouldn't be: this site plays the demo shop.)
            ToolCall("navigate", {"url": "https://example.com/", "reasoning": "leave"}),
            ToolCall(
                "report_bug",
                {
                    "title": "Save does nothing",
                    "severity": "high",
                    "category": "functional",
                    "expected": "Saved",
                    "actual": "nothing",
                    "step_ids": [1],
                    "evidence": "",
                    "reasoning": "seen",
                },
            ),
            ToolCall("finish", {"summary": "done", "reasoning": "done"}),
        ]
    )
    process_next(sessions, llm, make_execute(settings, LocalStorage(tmp_path), browser))

    with sessions() as session:
        stored = session.get(Run, run.id)
        assert stored.status == RunStatus.DONE, stored.error
        steps = session.query(Step).filter_by(run_id=run.id).order_by(Step.index).all()
        bugs = session.query(Bug).filter_by(run_id=run.id).all()

    agent_steps = [s for s in steps if s.action != "visit"]
    assert [s.action for s in agent_steps] == [
        "type",
        "navigate",
        "report_bug",
        "finish",
        # The crawl's axe best-practice findings (the fixture's index page has no <main>)
        # are reports too, so there are reports to merge.
        "dedupe",
        "verify_bug",
    ]
    assert agent_steps[1].blocked and "origin" in agent_steps[1].block_reason
    assert agent_steps[0].reasoning == "fill the name"
    assert [s.index for s in steps] == list(range(len(steps)))  # one numbering for the run
    [agent_bug] = [b for b in bugs if b.source == "agent"]
    assert agent_bug.step_indexes == [agent_steps[0].index]
    # Replay covers every agent action before the report, not just the steps the model listed.
    assert agent_bug.evidence["replay_from"] == agent_steps[0].index
    assert agent_bug.evidence["reported_at"] == agent_steps[2].index
    # FakeClient's default answer isn't a "reproduced" verdict, so replay dismisses it.
    assert agent_bug.status == "dismissed" and agent_bug.dismiss_reason.startswith("replay:")
    assert stored.summary["stop_reason"] == "finished"


def test_interactive_mode_is_refused_on_other_targets(sessions, workspace, settings, browser):
    with sessions() as session:
        run = Run(workspace_id=workspace.id, target_url="https://example.com/", mode="interactive")
        session.add(run)
        session.commit()
    process_next(
        sessions, FakeClient(), make_execute(settings, LocalStorage(settings.data_path()), browser)
    )
    with sessions() as session:
        stored = session.get(Run, run.id)
    assert stored.status == RunStatus.FAILED
    assert "interactive mode" in stored.error


class MergingJudge(FakeClient):
    """Dedup answer computed from the listing: the agent's report duplicates the HTTP 500."""

    def complete(self, prompt, system=None, cheap=True):
        self.calls.append({"method": "complete", "prompt": prompt, "cheap": cheap})
        numbers = {}
        for line in prompt.splitlines():
            number, _, rest = line.partition(". ")
            if number.isdigit():
                numbers[rest] = int(number)
        agent = next(n for text, n in numbers.items() if "Data fails to load" in text)
        server = next(n for text, n in numbers.items() if "HTTP 500" in text)
        return self._usage_text(json.dumps({"duplicates": [[agent, server]]}), prompt)

    def _usage_text(self, text, prompt):
        from worker.llm import TextResult

        return TextResult(text=text, usage=self._usage(self.cheap_model, prompt))


def test_an_agent_report_of_a_deterministic_finding_is_merged_not_replayed(
    sessions, workspace, settings, site_url, browser
):
    # The agent restates the server error the checks already found. Replay can't show a failed
    # request on screen, so replaying it would dismiss a real bug.
    with sessions() as session:
        run = Run(
            workspace_id=workspace.id, target_url=f"{site_url}/problems.html", mode="interactive"
        )
        session.add(run)
        session.commit()
    report = {
        "title": "Data fails to load",
        "severity": "high",
        "category": "functional",
        "expected": "data",
        "actual": "server error",
        "step_ids": [],
        "evidence": "",
        "reasoning": "seen",
    }
    llm = MergingJudge(
        decisions=[
            ToolCall("report_bug", report),
            ToolCall("finish", {"summary": "done", "reasoning": "done"}),
        ]
    )
    process_next(sessions, llm, make_execute(settings, LocalStorage(settings.data_path()), browser))

    with sessions() as session:
        bugs = session.query(Bug).filter_by(run_id=run.id).all()
        steps = session.query(Step).filter_by(run_id=run.id).all()
    agent = next(b for b in bugs if b.source == "agent")
    server = next(b for b in bugs if "HTTP 500" in b.title)
    assert agent.status == "dismissed" and agent.duplicate_of_id == server.id
    assert server.status == "confirmed"
    assert not any(s.action == "verify_bug" for s in steps)
    assert all(b.status == "confirmed" for b in bugs if b.source == "deterministic")


def test_a_dialog_the_agent_opened_is_probed_with_the_keyboard(
    sessions, workspace, settings, site_url, tmp_path, browser
):
    from worker.llm import ToolCall

    with sessions() as session:
        run = Run(
            workspace_id=workspace.id, target_url=f"{site_url}/keyboard.html", mode="interactive"
        )
        session.add(run)
        session.commit()
    llm = FakeClient(
        decisions=[
            ToolCall("click", {"element_id": 2, "reasoning": "open the newsletter dialog"}),
            ToolCall("finish", {"summary": "done", "reasoning": "done"}),
        ]
    )
    process_next(sessions, llm, make_execute(settings, LocalStorage(tmp_path), browser))

    with sessions() as session:
        stored = session.get(Run, run.id)
        assert stored.status == RunStatus.DONE, stored.error
        bugs = session.query(Bug).filter_by(run_id=run.id).all()
    [probe] = [b for b in bugs if (b.evidence or {}).get("check") == "keyboard"]
    assert probe.evidence["control"]["name"] == "Open bad dialog"
    assert probe.severity == "medium"
    assert probe.status == "confirmed"  # deterministic: not replayed again or judged
    assert {f["check"] for f in probe.evidence["failures"]} >= {"focus-in", "escape"}


def test_a_read_only_run_sends_nothing_and_its_summary_lists_what_was_refused(
    sessions, workspace, settings, site_url, tmp_path, browser, received_posts
):
    # A5: the run's "live site: never send data" reaches its browser.
    settings.review_pages = 0
    with sessions() as session:
        run = Run(
            workspace_id=workspace.id,
            target_url=f"{site_url}/read-only.html",
            mode="passive",
            read_only=True,
        )
        session.add(run)
        session.commit()
    llm = FakeClient(texts=['{"duplicates": []}'] * 3)

    process_next(sessions, llm, make_execute(settings, LocalStorage(tmp_path), browser))

    with sessions() as session:
        stored = session.get(Run, run.id)
        assert stored.status == RunStatus.DONE, stored.error
        titles = [b.title for b in session.query(Bug).filter_by(run_id=run.id)]
    assert received_posts == []
    assert {"request": f"POST {site_url}/sink/beacon", "page": f"{site_url}/read-only.html"} in (
        stored.summary["read_only_blocked"]
    )
    assert not any("/sink/" in title for title in titles)


def test_a_run_is_not_read_only_unless_asked(sessions, workspace, site_url):
    run = queue_run(sessions, workspace, f"{site_url}/")
    with sessions() as session:
        assert session.get(Run, run.id).read_only is False
