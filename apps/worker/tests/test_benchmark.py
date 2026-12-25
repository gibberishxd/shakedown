from types import SimpleNamespace

import pytest

from worker.benchmark import (
    HOLDOUT_BUGS_JSON,
    IntendedBehaviour,
    MatchDecision,
    PlantedBug,
    candidates_for,
    judge_name,
    load_intended,
    load_planted,
    match_report,
    print_scores,
    score,
)
from worker.llm import FakeClient

PLANTED = [
    PlantedBug(1, "/products/3", "JS error on Desk Lamp", "TypeError when opening product 3"),
    PlantedBug(2, "/profile", "Profile API 500", "GET /api/profile returns 500"),
    PlantedBug(5, "/cart", "Cart total ignores quantity", "2 mugs show $12 total"),
    PlantedBug(7, "/cart", "Discount applies twice", "double click applies SAVE10 twice"),
]
# Bug 9 lives on "/", but its $NaN price also shows up in the cart.
WITH_NAN = [*PLANTED, PlantedBug(9, "/", "Wool Socks price is $NaN", "decimal comma in price")]


def report(title, page, actual=""):
    return SimpleNamespace(
        title=title, page_url=f"http://localhost:5173{page}", expected="", actual=actual
    )


def decision(run, matched):
    return MatchDecision(
        run_id=run, report="r", page="/", candidates=[], matched=matched, reason=""
    )


def test_bugs_json_has_the_v5_planted_bugs():
    # Bug 13 (run 4) is only reachable when signed in: the order history. Bug 14 (v5, D137): a
    # buy box that shifts sideways on a phone, found by the scroll-shift probe. Bug 15 (v5,
    # D138): Log in dead once the page is scrolled, found by the CTA matrix. Bug 16 (v5, D145):
    # missing static files answered with the HTML page, found by the static probe. Bugs 17-19
    # (v5, D146): polling, duplicate requests and internal fields, found by the API checks. Bug
    # 20 (v5, D147): a footer link that leads home, found by the link-target check. Bugs 21, 22
    # (v5, D150): a scroll trap and a covered link, found by the hazard probes.
    planted = load_planted()
    assert [b.id for b in planted] == list(range(1, 23))
    assert planted[12].page == "/orders" and planted[12].detection == "agent"
    assert planted[13].detection == "deterministic" and planted[13].page == "/products/1"
    assert planted[14].detection == "deterministic" and planted[14].page == "/"
    assert planted[15].detection == "deterministic" and planted[15].page == "/"
    assert all(b.detection == "deterministic" for b in planted[16:22])


def test_candidates_are_narrowed_by_page():
    assert [b.id for b in candidates_for("http://localhost:5173/cart", PLANTED)] == [5, 7]


def test_unknown_page_considers_every_planted_bug():
    assert len(candidates_for("http://localhost:5173/checkout", PLANTED)) == len(PLANTED)


def test_match_uses_the_cheap_model_and_records_the_decision():
    llm = FakeClient(texts=['{"match": 5, "reason": "same wrong total"}'])
    result = match_report(llm, "run-1", report("Total wrong for 2 mugs", "/cart"), PLANTED)
    assert result.matched == 5
    assert result.candidates == [5, 7]
    assert result.reason == "same wrong total"
    assert llm.calls[0]["cheap"] is True


def test_match_outside_the_candidates_is_rejected():
    llm = FakeClient(texts=['{"match": 1, "reason": "?"}'])  # bug 1 isn't on /cart
    assert match_report(llm, "r", report("x", "/cart"), PLANTED).matched is None


def test_unclear_answer_is_no_match():
    llm = FakeClient(texts=["I think it's bug five"])
    assert match_report(llm, "r", report("x", "/cart"), PLANTED).matched is None


def test_no_match_on_the_page_widens_to_every_planted_bug():
    llm = FakeClient(
        texts=[
            '{"match": null, "reason": "not about quantity or discounts"}',
            '{"match": 9, "reason": "the same NaN price, seen in the cart"}',
        ]
    )
    result = match_report(llm, "r", report("Cart total shows $NaN", "/cart"), WITH_NAN)
    assert result.matched == 9
    assert result.candidates == [1, 2, 5, 7, 9]
    assert len(llm.calls) == 2
    assert "Wool Socks" in llm.calls[1]["prompt"]


def test_match_on_the_page_needs_only_one_call():
    llm = FakeClient(texts=['{"match": 5, "reason": "same wrong total"}'])
    match_report(llm, "r", report("Total wrong for 2 mugs", "/cart"), PLANTED)
    assert len(llm.calls) == 1


def test_no_second_call_when_every_bug_was_already_a_candidate():
    llm = FakeClient(texts=['{"match": null, "reason": "none of these"}'])
    result = match_report(llm, "r", report("Odd spacing", "/checkout"), PLANTED)
    assert result.matched is None
    assert len(llm.calls) == 1


def test_scores():
    buggy = {
        "a": [decision("a", 1), decision("a", 2), decision("a", None)],  # 2 found, 1 false report
        "b": [decision("b", 1), decision("b", 1)],  # 1 found (a duplicate still counts as real)
    }
    scores = score(
        buggy,
        clean_reports={"c": 3},
        planted=PLANTED,
        costs=[0.2, 0.4, 0.3],
        durations=[60, 120, 90],
        provider="fake",
        model="m",
        git_commit="abc",
    )
    assert scores.recall == pytest.approx(((2 / 4) + (1 / 4)) / 2)
    assert scores.precision == pytest.approx(4 / 5)
    assert scores.false_alarms == 3
    assert scores.avg_cost_usd == pytest.approx(0.3)
    assert scores.per_bug[1]["found_runs"] == 2
    assert scores.per_bug[5]["found_runs"] == 0


def test_scores_with_no_reports_are_zero_not_an_error():
    scores = score({"a": []}, {}, PLANTED, [], [], "fake", "m", "abc")
    assert scores.recall == 0 and scores.precision == 0 and scores.false_alarms == 0


@pytest.mark.parametrize("answer", ['{"match": "5"}', '{"match": 5.0}', '{"match": " 5 "}'])
def test_match_accepts_the_id_as_a_string_or_float(answer):
    # A local model answered "match": "2" while its reason said "matches known bug 2".
    llm = FakeClient(texts=[answer])
    assert match_report(llm, "r", report("Total wrong", "/cart"), PLANTED).matched == 5


def test_judge_name_is_the_provider_and_the_model_that_answers_cheap_calls():
    llm = SimpleNamespace(provider="claude", agent_model="claude-sonnet-5-5", cheap_model="haiku")
    assert judge_name(llm) == "claude/haiku"


def test_scores_record_the_judge():
    scores = score({}, {}, PLANTED, [], [], "ollama", "qwen", "abc", judge="ollama/gemma4:12b")
    assert scores.judge == "ollama/gemma4:12b"


# --- honest numbers: AI-only recall, holdout, judge, rescore commit ----------------------------

MIXED = [
    PlantedBug(1, "/", "Console error", "", detection="deterministic"),
    PlantedBug(2, "/", "Broken link", "", detection="deterministic"),
    PlantedBug(5, "/cart", "Total ignores quantity", "", detection="agent"),
    PlantedBug(6, "/checkout", "Invalid email accepted", "", detection="agent"),
]


def test_ai_recall_counts_only_the_bugs_that_need_judgement():
    # Run a: both deterministic bugs and one of the two AI bugs. Run b: deterministic only.
    buggy = {"a": [decision("a", 1), decision("a", 2), decision("a", 5)], "b": [decision("b", 1)]}
    scores = score(buggy, {}, MIXED, [], [], "fake", "m", "abc")
    assert scores.recall == pytest.approx((3 / 4 + 1 / 4) / 2)
    assert scores.ai_recall == pytest.approx((1 / 2 + 0 / 2) / 2)


def test_load_planted_reads_how_each_bug_can_be_detected():
    shop = load_planted()
    assert {b.detection for b in shop} == {"deterministic", "agent"}
    deterministic = [b.id for b in shop if b.detection == "deterministic"]
    assert deterministic == [1, 2, 3, 4, *range(14, 23)]


def test_holdout_has_its_own_planted_bugs_of_the_same_kinds():
    holdout = load_planted(HOLDOUT_BUGS_JSON)
    assert len(holdout) == 6
    assert {b.detection for b in holdout} == {"deterministic", "agent"}
    shop_titles = {b.title for b in load_planted()}
    assert not shop_titles & {b.title for b in holdout}


def test_per_bug_results_say_how_each_bug_is_detected():
    scores = score({"a": [decision("a", 5)]}, {}, MIXED, [], [], "fake", "m", "abc")
    assert scores.per_bug[5] == {
        "title": "Total ignores quantity",
        "found_runs": 1,
        "detection": "agent",
    }


# --- Run 3, H2: what verification throws away ----------------------------------------------


def staged(run, matched, stage="verified", failure_kind=None):
    return MatchDecision(
        run_id=run,
        report="r",
        page="/",
        candidates=[],
        matched=matched,
        reason="",
        stage=stage,
        failure_kind=failure_kind,
    )


FUNNEL_RUNS = {
    "a": [
        staged("a", 1),  # verified, matches bug 1
        staged("a", 5, "could_not_replay", "element_not_found"),  # correct but discarded
        staged("a", None, "judge_said_no"),  # discarded, and rightly so
        staged("a", 1, "duplicate"),  # merged into the first report
    ],
    "b": [
        staged("b", 7, "judge_said_no"),  # correct but discarded
        staged("b", 7, "verified"),  # ...but another report of bug 7 survived
        staged("b", None, "verified"),  # verified, matches nothing: lowers precision
    ],
}


def test_recall_and_precision_count_only_reports_that_survived_verification():
    scores = score(FUNNEL_RUNS, {}, PLANTED, [], [], "fake", "m", "abc")
    assert scores.recall == pytest.approx((1 / 4 + 1 / 4) / 2)  # a: {1}, b: {7}
    assert scores.precision == pytest.approx(2 / 3)  # 3 surviving reports, 2 matched


def test_recall_before_verification_counts_every_report_except_duplicates():
    scores = score(FUNNEL_RUNS, {}, PLANTED, [], [], "fake", "m", "abc")
    assert scores.recall_before == pytest.approx((2 / 4 + 1 / 4) / 2)  # a: {1, 5}, b: {7}


def test_the_verification_funnel_counts_each_stage_and_why_reports_were_discarded():
    funnel = score(FUNNEL_RUNS, {}, PLANTED, [], [], "fake", "m", "abc").verification
    assert funnel["reported"] == 7
    assert funnel["verified"] == 3
    assert funnel["duplicates"] == 1
    assert funnel["discarded_at_replay"] == 3
    assert funnel["discard_reasons"] == {"element_not_found": 1, "judge_said_no": 2}


def test_correct_but_discarded_counts_discarded_reports_that_match_a_planted_bug():
    scores = score(FUNNEL_RUNS, {}, PLANTED, [], [], "fake", "m", "abc")
    assert scores.correct_but_discarded == 2  # bug 5 in run a, bug 7 in run b
    # Bug 5 in run a was lost entirely; bug 7 in run b survived through another report.
    assert scores.verification["bugs_lost"] == 1


def test_false_alarms_before_and_after_verification():
    scores = score({}, {"clean": 1}, PLANTED, [], [], "fake", "m", "abc", clean_before={"clean": 4})
    assert scores.false_alarms == 1.0
    assert scores.false_alarms_before == 4.0


def test_false_alarms_before_verification_default_to_the_ones_after():
    scores = score({}, {"clean": 2}, PLANTED, [], [], "fake", "m", "abc")
    assert scores.false_alarms_before == 2.0


def test_stage_of_a_bug_follows_how_verification_ended():
    from worker.benchmark import stage_of

    def bug(status, reason=None, evidence=None, duplicate=False):
        return SimpleNamespace(
            status=status,
            dismiss_reason=reason,
            evidence=evidence or {},
            duplicate_of_id="x" if duplicate else None,
        )

    assert stage_of(bug("confirmed")) == ("verified", None)
    assert stage_of(bug("candidate")) == ("verified", None)  # never checked: still reported
    assert stage_of(bug("dismissed", "replay: works fine")) == ("judge_said_no", None)
    failed = {"replay_failure": {"kind": "timeout"}}
    assert stage_of(bug("dismissed", "could not replay: x", failed)) == (
        "could_not_replay",
        "timeout",
    )
    # Runs from before failure kinds were stored.
    assert stage_of(bug("dismissed", "could not replay: x")) == ("could_not_replay", "unknown")
    assert stage_of(bug("dismissed", "duplicate of: y", duplicate=True)) == ("duplicate", None)
    # Run 5, K2: the reviewer dropped the explorer's report before replay.
    assert stage_of(bug("dismissed", "reviewer: a design choice")) == ("reviewer_said_no", None)


def test_a_paused_runs_unchecked_candidates_are_pending_not_verified():
    """Open question 9: a run paused on a usage limit before verification ran. Its candidates
    were never checked, so they mustn't count as found until the run is resumed and verified."""
    from worker.benchmark import stage_of

    def bug(status, run_status):
        return SimpleNamespace(
            status=status,
            dismiss_reason=None,
            evidence={},
            duplicate_of_id=None,
            run=SimpleNamespace(status=run_status),
        )

    assert stage_of(bug("candidate", "paused")) == ("pending", None)
    assert stage_of(bug("confirmed", "paused")) == ("verified", None)  # checked before the pause
    assert stage_of(bug("candidate", "done")) == ("verified", None)  # the loop's out-of-budget


def test_pending_reports_are_counted_apart_and_never_found():
    pending = MatchDecision("a", "r", "/cart", [5], 5, "x", stage="pending")
    scores = score({"a": [pending]}, {"clean": 0}, PLANTED, [], [], "fake", "m", "abc")
    assert scores.recall == 0.0
    assert scores.verification["pending"] == 1
    assert scores.verification["verified"] == 0


def test_reports_the_reviewer_dropped_count_as_discarded():
    dropped = MatchDecision("a", "r", "/cart", [5], 5, "x", stage="reviewer_said_no")
    scores = score({"a": [dropped]}, {}, PLANTED, [], [], "fake", "m", "abc")
    funnel = scores.verification
    assert scores.correct_but_discarded == 1
    assert funnel["discard_reasons"] == {"reviewer_said_no": 1}


def test_printed_scores_show_what_verification_threw_away(capsys):
    from worker.benchmark import print_scores

    print_scores(score(FUNNEL_RUNS, {"c": 0}, PLANTED, [], [], "fake", "m", "abc"))
    out = capsys.readouterr().out
    assert "reported 7 → verified 3 (duplicates 1, discarded at replay 3)" in out
    assert "correct but discarded  2" in out
    assert "element_not_found 1, judge_said_no 2" in out
    assert "recall before verification" in out
    assert "false alarms before verification" in out


def test_a_benchmark_records_the_reviewer_and_its_cost_with_the_settings():
    from worker.benchmark import reviewer_of

    with_reviewer = SimpleNamespace(
        reviewer_provider="ollama", reviewer_model="qwen3:14b", reviewer_cost_usd=0.0
    )
    without = SimpleNamespace(reviewer_provider=None, reviewer_model=None, reviewer_cost_usd=0.0)
    assert reviewer_of([with_reviewer, with_reviewer]) == "ollama/qwen3:14b"
    assert reviewer_of([without]) == ""
    assert reviewer_of([]) == ""
    scores = score(FUNNEL_RUNS, {}, PLANTED, [], [], "fake", "m", "abc", reviewer="ollama/x")
    assert scores.reviewer == "ollama/x"


# --- Run 6, L1: estimated API cost per run and per verified planted bug ------------------------


def test_estimated_cost_per_run_and_per_verified_planted_bug():
    buggy = {
        "a": [decision("a", 1), decision("a", 2), decision("a", None)],  # 2 verified bugs
        "b": [decision("b", 1)],  # 1 verified bug
    }
    scores = score(
        buggy,
        {"c": 0},
        PLANTED,
        [0, 0, 0],
        [],
        "claude-cli",
        "claude-haiku-5-5",
        "abc",
        estimated_costs={"a": 0.40, "b": 0.20, "c": 0.30},
    )
    assert scores.avg_estimated_cost_usd == pytest.approx(0.30)  # every run, clean included
    # The buggy runs' cost over the planted bugs they verified: $0.60 / 3.
    assert scores.estimated_cost_per_verified_bug == pytest.approx(0.20)


def test_no_verified_bug_means_no_cost_per_bug_rather_than_a_division_by_zero():
    scores = score(
        {"a": [decision("a", None)]},
        {},
        PLANTED,
        [],
        [],
        "fake",
        "m",
        "abc",
        estimated_costs={"a": 0.5},
    )
    assert scores.estimated_cost_per_verified_bug is None


def test_without_estimates_the_cost_is_not_measured():
    scores = score({"a": [decision("a", 1)]}, {}, PLANTED, [], [], "fake", "m", "abc")
    assert scores.avg_estimated_cost_usd is None
    assert scores.estimated_cost_per_verified_bug is None


def test_printed_estimates_are_labelled_as_estimates(capsys):
    from worker.benchmark import print_scores

    print_scores(
        score(
            {"a": [decision("a", 1)]},
            {},
            PLANTED,
            [0],
            [],
            "claude-cli",
            "claude-haiku-5-5",
            "abc",
            estimated_costs={"a": 0.12},
        )
    )
    out = capsys.readouterr().out
    assert "est. API cost / run" in out and "$0.120" in out
    assert "est. API cost / verified bug" in out
    assert "estimate" in out.lower()


# --- Run 6, L1: a claude-cli benchmark runs on pinned model IDs only ---------------------------


def test_a_claude_cli_benchmark_refuses_a_bare_alias():
    from worker.benchmark import check_pinned_models
    from worker.llm.claude_cli import ClaudeCliClient

    with pytest.raises(ValueError, match="alias"):
        check_pinned_models([ClaudeCliClient(agent_model="sonnet")])
    with pytest.raises(ValueError, match="alias"):
        check_pinned_models([ClaudeCliClient(cheap_model="haiku")])
    check_pinned_models([ClaudeCliClient(), FakeClient(), None])  # pinned or not claude-cli


# --- Run 7: benchmark v2 (the four unplanted demo behaviours fixed) ----------------------------


def test_scores_carry_the_benchmark_version_and_print_it(capsys):
    from worker.benchmark import BENCHMARK_VERSION, print_scores

    assert BENCHMARK_VERSION == "v5"  # D137: the shop's new planted bugs (14 on)
    scores = score({"a": [decision("a", 1)]}, {}, PLANTED, [], [], "fake", "m", "abc")
    assert scores.benchmark_version == "v5"
    print_scores(scores)
    assert "benchmark v5" in capsys.readouterr().out.lower()


# Run 8, N3: confidence intervals on recall.
def test_scores_carry_intervals_over_bug_run_slots():
    buggy = {"a": [decision("a", 1), decision("a", 2), decision("a", 5)], "b": [decision("b", 1)]}
    scores = score(buggy, {}, MIXED, [], [], "fake", "m", "abc")
    ai = scores.intervals["ai_recall"]
    assert (ai["k"], ai["n"]) == (1, 4)  # 2 AI bugs × 2 runs, one found
    assert ai["recall"] == pytest.approx(scores.ai_recall)
    assert ai["wilson"][0] < 0.25 < ai["wilson"][1]
    every = scores.intervals["recall"]
    assert (every["k"], every["n"]) == (4, 8)


def test_intervals_count_only_verified_reports():
    buggy = {"a": [staged("a", 5, stage="judge_said_no")]}
    scores = score(buggy, {}, MIXED, [], [], "fake", "m", "abc")
    assert scores.intervals["ai_recall"]["k"] == 0


def test_printed_scores_show_the_intervals(capsys):
    from worker.benchmark import print_scores

    buggy = {"a": [decision("a", 5)], "b": []}
    print_scores(score(buggy, {}, MIXED, [], [], "fake", "m", "abc"))
    out = capsys.readouterr().out
    assert "95% interval" in out and "Wilson" in out and "bootstrap" in out


def test_intervals_can_be_computed_from_a_saved_result_and_pooled():
    from worker.benchmark import intervals_from_details

    def saved(runs, decisions):
        return {"runs": {"buggy": runs}, "decisions": decisions}

    first = saved(["a", "b"], [{"run_id": "a", "matched": 5, "stage": "verified"}])
    second = saved(
        ["c"],
        [
            {"run_id": "c", "matched": 6, "stage": "verified"},
            {"run_id": "c", "matched": 5, "stage": "could_not_replay"},  # not counted
        ],
    )
    one = intervals_from_details([first], MIXED, "shop")["ai_recall"]
    assert (one["k"], one["n"]) == (1, 4)
    pooled = intervals_from_details([first, second], MIXED, "shop")["ai_recall"]
    assert (pooled["k"], pooled["n"]) == (2, 6)


def test_holdout_intervals_come_from_the_holdout_part_of_a_result():
    from worker.benchmark import intervals_from_details

    details = {
        "runs": {"buggy": [], "holdout_buggy": ["h"]},
        "decisions": [],
        "holdout": {"decisions": [{"run_id": "h", "matched": 5, "stage": "verified"}]},
    }
    ai = intervals_from_details([details], MIXED, "holdout")["ai_recall"]
    assert (ai["k"], ai["n"]) == (1, 2)


# --- Run 10: the owner's matcher rules (D122.2, D122.3) --------------------------------------

RETURNS = PlantedBug(
    3,
    "/",
    "Footer link leads to a 404",
    "points to /return-policy",
    "deterministic",
    link_target="/return-policy",
)


def finding(title, page, source="deterministic", evidence=None):
    return SimpleNamespace(
        title=title,
        page_url=f"http://localhost:5173{page}",
        expected="",
        actual="",
        source=source,
        evidence=evidence or {},
    )


def test_the_judge_is_told_the_three_rules():
    from worker.benchmark import MATCH_SYSTEM

    text = MATCH_SYSTEM.lower()
    assert "also complains about something else" in text  # a
    assert "one fix" in text and "root cause" in text  # b
    assert "same page" in text  # c


def test_rule_b_says_the_same_kind_of_problem_elsewhere_is_not_the_same_cause():
    """OPEN_QUESTIONS 15: the judge took "a guest name overflows the bookings list" for "the room
    title overflows" (a different element, a different fix)."""
    from worker.benchmark import MATCH_SYSTEM

    text = MATCH_SYSTEM.lower()
    assert "same kind of problem" in text and "different element" in text
    assert "name the fix" in text


def test_the_judge_names_the_rule_it_matched_by():
    llm = FakeClient(texts=['{"match": 5, "rule": "same_cause", "reason": "one fix"}'])
    result = match_report(llm, "r", report("Cart shows NaN for 2.5 mugs", "/cart"), PLANTED)
    assert (result.matched, result.rule) == (5, "same_cause")


def test_an_unknown_rule_is_not_recorded():
    llm = FakeClient(texts=['{"match": 5, "rule": "vibes", "reason": "?"}'])
    result = match_report(llm, "r", report("Total wrong", "/cart"), PLANTED)
    assert (result.matched, result.rule) == (5, "describes")


def test_no_match_has_no_rule():
    llm = FakeClient(texts=['{"match": null, "rule": "describes", "reason": "different"}'] * 2)
    result = match_report(llm, "r", report("Logo is blurry", "/cart"), PLANTED)
    assert (result.matched, result.rule) == (None, None)


def test_a_deterministic_finding_on_a_broken_links_target_is_that_bug():
    """D122.3: axe on bug 3's 404 page is bug 3, decided without the judge."""
    llm = FakeClient(texts=[])
    found = finding("axe: page must have one main landmark", "/return-policy")
    result = match_report(llm, "r", found, [*PLANTED, RETURNS])
    assert (result.matched, result.rule) == (3, "bug_page")
    assert llm.calls == []


def test_a_failed_request_to_a_broken_links_target_is_that_bug():
    failed = {"failed_requests": [{"url": "http://localhost:5173/return-policy", "status": 404}]}
    found = finding("GET /return-policy fails with HTTP 404", "/", evidence=failed)
    result = match_report(FakeClient(texts=[]), "r", found, [*PLANTED, RETURNS])
    assert (result.matched, result.rule) == (3, "bug_page")


def test_an_agent_report_on_the_target_page_still_goes_to_the_judge():
    llm = FakeClient(texts=['{"match": null, "reason": "a layout complaint"}'] * 2)
    agent = finding("Heading too small", "/return-policy", source="agent")
    assert match_report(llm, "r", agent, [*PLANTED, RETURNS]).matched is None
    assert llm.calls


def test_bug_3_names_its_broken_links_target():
    by_id = {b.id: b for b in load_planted()}
    assert by_id[3].link_target == "/return-policy"
    assert all(b.link_target is None for i, b in by_id.items() if i != 3)


def test_the_judge_sees_a_bugs_root_cause_when_bugs_json_gives_one():
    bug = PlantedBug(1, "/x", "Converter accepts invalid numerals", "IVX shows 4", cause="no check")
    llm = FakeClient(texts=['{"match": 1, "reason": "same cause"}'])
    match_report(llm, "r", report("ABC shows NaN", "/x"), [bug])
    assert "Cause: no check" in llm.calls[0]["prompt"]


# --- Intended behaviour (D133): deliberate demo behaviour isn't a false alarm -------------------

ORDERS_NOT_SAVED = IntendedBehaviour(
    "B4", "/checkout", "Placed orders aren't saved", "the confirmation says it's a demo"
)


def test_bugs_json_lists_the_shops_intended_behaviour():
    assert [b.id for b in load_intended()] == ["B4"]
    assert load_intended(HOLDOUT_BUGS_JSON) == []


def test_a_report_of_intended_behaviour_is_recorded_as_such():
    llm = FakeClient(
        texts=[
            '{"match": null, "reason": "no planted bug"}',
            '{"match": "B4", "reason": "the demo never saves orders"}',
        ]
    )
    result = match_report(
        llm, "r", report("Order never appears", "/orders"), PLANTED, [ORDERS_NOT_SAVED]
    )
    assert result.matched is None and result.intended == "B4"
    assert result.rule == "intended" and "never saves orders" in result.reason
    assert "Placed orders aren't saved" in llm.calls[-1]["prompt"]


def test_intended_behaviour_is_only_asked_about_when_no_planted_bug_matches():
    llm = FakeClient(texts=['{"match": 5, "reason": "same wrong total"}'])
    result = match_report(
        llm, "r", report("Total wrong for 2 mugs", "/cart"), PLANTED, [ORDERS_NOT_SAVED]
    )
    assert result.matched == 5 and result.intended is None
    assert len(llm.calls) == 1


def test_an_answer_outside_the_intended_list_is_no_match():
    llm = FakeClient(texts=['{"match": null}', '{"match": "B6", "reason": "?"}'])
    result = match_report(llm, "r", report("x", "/checkout"), PLANTED, [ORDERS_NOT_SAVED])
    assert result.intended is None and result.rule is None


def test_intended_behaviour_is_left_out_of_precision_and_counted_apart():
    intended = staged("a", None)
    intended.intended = "B4"
    scores = score(
        {"a": [staged("a", 1), staged("a", None), intended]},
        {"clean": 0},
        PLANTED,
        [],
        [],
        "p",
        "m",
        "c",
    )
    assert scores.precision == 0.5  # 1 of the 2 counted reports, not 1 of 3
    assert scores.verification["intended"] == 1


def test_printed_scores_list_intended_behaviour_apart(capsys):
    intended = staged("a", None)
    intended.intended = "B4"
    scores = score({"a": [staged("a", 1), intended]}, {"c": 0}, PLANTED, [], [], "p", "m", "c")
    print_scores(scores)
    assert "intended       1 buggy, 0 clean" in capsys.readouterr().out


@pytest.mark.parametrize("answer", ['"B4."', '" b4 "', '"B4"'])
def test_an_intended_id_is_read_however_the_judge_writes_it(answer):
    # gemma4:12b answers "B4." (it copies the dot from the list), as judges wrote 2.0 for 2.
    llm = FakeClient(texts=['{"match": null}', f'{{"match": {answer}, "reason": "demo"}}'])
    result = match_report(llm, "r", report("x", "/checkout"), PLANTED, [ORDERS_NOT_SAVED])
    assert result.intended == "B4"
