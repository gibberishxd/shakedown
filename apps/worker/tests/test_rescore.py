"""Run 10: re-scoring saved results with the owner's matcher rules (pure parts)."""

from worker.benchmark import BUGS_JSON
from worker.rescore import Change, cause_of, changed_decisions, keyed, planted_at


def d(run, report, matched, rule=None):
    return {"run_id": run, "report": report, "matched": matched, "stage": "verified", "rule": rule}


def test_repeated_titles_in_a_run_are_kept_apart():
    keys = keyed([d("a", "x", 1), d("a", "x", None), d("b", "x", 2)])
    assert set(keys) == {("a", "x", 0), ("a", "x", 1), ("b", "x", 0)}


def test_only_decisions_whose_match_moved_are_changes():
    before = [d("a", "x", None), d("a", "y", 5), d("a", "z", 3)]
    after = [d("a", "x", 9, "same_cause"), d("a", "y", 5), d("a", "z", None)]
    changes = changed_decisions(before, after)
    assert [(c.report, c.before, c.after, c.rule) for c in changes] == [
        ("x", None, 9, "same_cause"),
        ("z", 3, None, None),
    ]


def test_a_change_the_old_prompt_also_makes_today_is_judge_noise():
    change = Change("a", "x", "verified", None, 9, "describes", "")
    assert cause_of(change, old_today=9) == "judge noise"
    assert cause_of(change, old_today=None) == "rules"
    assert cause_of(Change("a", "x", "verified", None, 3, "bug_page", ""), 3) == "rules"


def test_a_result_is_scored_against_the_bugs_of_its_own_commit(monkeypatch):
    # The old file comes from `git show COMMIT:path`; CI clones without history, so the test
    # hands it over itself: 12 planted bugs, as at M1 (bug 13 came with run 4).
    import json
    import subprocess

    old = {"bugs": [b for b in json.loads(BUGS_JSON.read_text())["bugs"] if b["id"] != 13]}
    for bug in old["bugs"]:
        bug.pop("link_target", None)  # run 10's field didn't exist yet

    def fake_git(args, **kwargs):
        assert args[:2] == ["git", "show"] and args[2].startswith("70e7659:")
        return subprocess.CompletedProcess(args, 0, stdout=json.dumps(old), stderr="")

    monkeypatch.setattr("worker.rescore.subprocess.run", fake_git)
    planted = planted_at("70e7659", BUGS_JSON)
    assert [b.id for b in planted] == list(range(1, 13))
    # Today's run-10 field is carried over by id.
    assert next(b for b in planted if b.id == 3).link_target == "/return-policy"


def test_an_unknown_commit_falls_back_to_todays_bugs():
    assert len(planted_at("0000000", BUGS_JSON)) == 13


def test_a_real_world_rows_reports_are_keyed_by_their_title():
    # results.jsonl stores {"title": ...}; changed_decisions compares by "report".
    stored = [{"title": "x", "matched": None, "stage": "verified", "run_id": "a"}]
    rekeyed = [{**r, "report": r["title"]} for r in stored]
    assert set(keyed(rekeyed)) == {("a", "x", 0)}
