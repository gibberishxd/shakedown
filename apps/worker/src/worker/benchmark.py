"""The benchmark: how good is the agent, measured against the demo shop's planted bugs.

`uv run worker bench` (or `npm run bench`) runs the agent N times on the buggy shop and once on
the clean shop, matches every reported bug to apps/demo/bugs.json, and prints and stores:
recall (share of planted bugs found), precision (share of reports that were real planted bugs),
false alarms (reports on the clean shop, where every report is wrong), average cost and
duration, plus provider, model and git commit.

Matching a report to a planted bug: the cheap model judges whether the report describes one of
the bugs planted on its page; if none fits, it is asked again with every planted bug. Every
decision is saved so a human can spot-check it. The owner's rules (run 10, D122): a report that
clearly describes the bug counts even if it also complains about something else; a different
symptom counts if one fix clearly solves both; a different bug on the same page doesn't. A
deterministic finding on a planted broken link's target page is that bug, without the judge.
"""

import json
import subprocess
import time
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy.orm import Session, sessionmaker

from worker.config import REPO_ROOT
from worker.db.models import BenchmarkResult, Bug, Run, Workspace
from worker.llm import LLMClient
from worker.queue import BENCHMARK_SLUG, FINAL
from worker.stats import fmt, recall_interval
from worker.verify import parse_json_object

BUGS_JSON = REPO_ROOT / "apps" / "demo" / "bugs.json"
# Which version of the demo apps a result was measured on. Bump it whenever the apps change in a
# way that can move scores, so old and new results are never compared as if they were the same.
#   v1: runs 1-6.
#   v2 (run 7): four unplanted behaviours run 6's agents reported fixed in both builds: the
#       profile's recent orders, a double-clicked "Add to cart", and the holdout's past dates and
#       dates outside a room's availability.
#   v3 (run 10): the shop's real but unplanted bugs run 9's deep review found, fixed in both
#       builds (docs/DEEP_REVIEW_RUN9.md: C1-C5, B3, B5, B8, R1). The 13 planted bugs and the
#       holdout app are unchanged, so holdout results stay comparable with v2; shop results don't.
#   v4 (after run 10): the next real but unplanted bugs, fixed in both builds of each app
#       (docs/DEEP_REVIEW_RUN10.md): the shop's N1 and L1 (checkout errors), and the holdout's
#       H1-H6. The holdout changes for the first time, so neither app compares directly with v3.
#   v5 (D137 on): new planted bugs in the shop only, one per new detector (bug 14: a buy box
#       that shifts sideways on a phone; bug 15: Log in dead once the page is scrolled; bug 16:
#       missing static files answered with the HTML page, the HTML not cache-controlled; bugs
#       17-19: a 150 KB answer polled every 15 s, a GET three times per page load, internal
#       fields in a public answer; bug 20: a footer link named after a page that leads
#       home; bug 21: a map that takes the mouse wheel; bug 22: a floating button covering a
#       link on a phone). The
#       holdout is unchanged until the owner says so. Bug 8 stays "agent" (D142, reverting
#       D141): an agent must reach it before the click watch (D140) can judge it, so AI-only
#       recall stays over 9 shop bugs.
BENCHMARK_VERSION = "v5"
# The holdout app: same kinds of bugs, different specifics. Never tune prompts against it.
HOLDOUT_BUGS_JSON = REPO_ROOT / "apps" / "demo2" / "bugs.json"

MATCH_SYSTEM = """You match bug reports from an automated tester to a list of known, planted \
bugs. Decide which known bug (if any) the report describes. The rules:
1. "describes": the report clearly describes the known bug. It still counts if the same report \
also complains about something else.
2. "same_cause": the report shows a different symptom with the same root cause, so that one fix \
to the known bug would clearly fix the reported symptom too. If you are not sure one fix solves \
both, it does not count. The same kind of problem on a different element, page or feature (another \
text that overflows, another field without validation) is not the same cause. When you use this \
rule, name the fix that solves both in the reason.
3. A different problem that is only on the same page, or in the same feature, does not count.
Answer with only JSON:
{"match": <known bug id or null>, "rule": "describes" | "same_cause" | null, \
"reason": "one sentence"}"""
MATCH_RULES = ("describes", "same_cause")

INTENDED_SYSTEM = """You check whether a bug report from an automated tester describes behaviour \
the app's team made deliberately. You get the report and a list of known, intended behaviours. \
It matches only when the report clearly describes one of them; a different problem on the same \
page or in the same feature does not count.
Answer with only JSON: {"match": <intended behaviour id or null>, "reason": "one sentence"}"""


@dataclass(frozen=True)
class IntendedBehaviour:
    """D133: deliberate behaviour of a demo app (bugs.json "intended"). A report of it isn't a
    planted bug and isn't a false alarm: it is listed apart and left out of both."""

    id: str
    page: str
    title: str
    description: str


@dataclass(frozen=True)
class PlantedBug:
    id: int
    page: str
    title: str
    description: str
    # "deterministic": the free checks can find it. "agent": it needs judgement.
    detection: str = "agent"
    # Run 10: the root cause, when the description doesn't say it (real-world bugs, from the
    # fix commit), so the judge can apply the same-cause rule.
    cause: str = ""
    # Run 10 (D122.3): a broken link's target. A deterministic finding on that page (axe on the
    # 404 page) or a failed request to it is this bug.
    link_target: str | None = None


# Stages where a report was thrown away (a duplicate isn't: its original still counts).
DISCARD_STAGES = ("judge_said_no", "could_not_replay", "reviewer_said_no")


@dataclass
class MatchDecision:
    run_id: str
    report: str
    page: str
    candidates: list[int]
    matched: int | None
    reason: str
    # How verification ended for this report: "verified" (kept: confirmed, or never checked),
    # "judge_said_no" (replayed, the model didn't see it), "could_not_replay", "duplicate",
    # "reviewer_said_no" (the reviewer tier dropped it before replay, run 5), "unverified"
    # (deep mode, run 9: neither replay nor a re-measurement could check it), "pending" (run
    # 10: the run paused before verification reached it).
    stage: str = "verified"
    failure_kind: str | None = None  # for "could_not_replay": evidence.replay_failure.kind
    # Run 10: why it matched: "describes", "same_cause" (the judge) or "bug_page" (a
    # deterministic finding on a broken link's target); D133: "intended". None when nothing
    # matched.
    rule: str | None = None
    # D133: the intended behaviour (bugs.json "intended") the report describes, when it
    # matched no planted bug. Such a report counts neither for nor against the agent.
    intended: str | None = None


@dataclass
class BenchmarkScores:
    provider: str
    model: str
    git_commit: str
    runs_buggy: int
    recall: float
    precision: float
    false_alarms: float
    avg_cost_usd: float
    avg_duration_s: float
    per_bug: dict[int, dict] = field(default_factory=dict)
    decisions: list[MatchDecision] = field(default_factory=list)
    judge: str = ""  # "provider/model" that matched reports to planted bugs
    # Recall over the bugs that need judgement only: the number to compare models by.
    ai_recall: float = 0.0
    holdout: "BenchmarkScores | None" = None  # the same scores on the holdout app
    rescore_commit: str | None = None  # set by `bench --rescore`
    # What verification did (run 3): see score().
    recall_before: float = 0.0
    ai_recall_before: float = 0.0
    false_alarms_before: float = 0.0
    correct_but_discarded: int = 0
    reviewer: str = ""  # "provider/model" of the reviewer tier, "" when the runs had none
    verification: dict = field(default_factory=dict)
    # Run 6, L1: API-equivalent cost (an estimate for claude-cli), None when not measured.
    avg_estimated_cost_usd: float | None = None
    estimated_cost_per_verified_bug: float | None = None
    reported_models: list[str] = field(default_factory=list)  # what the providers said ran
    benchmark_version: str = BENCHMARK_VERSION
    # Run 8, N3: 95% intervals on recall ("ai_recall", "recall"), see worker/stats.py.
    intervals: dict = field(default_factory=dict)
    # D133: clean-build reports of intended behaviour, not counted as false alarms.
    clean_intended: list[MatchDecision] = field(default_factory=list)


def load_planted(path: Path = BUGS_JSON) -> list[PlantedBug]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return [
        PlantedBug(
            b["id"],
            b["page"],
            b["title"],
            b["description"],
            b["detection"],
            cause=b.get("cause", ""),
            link_target=b.get("link_target"),
        )
        for b in data["bugs"]
    ]


def load_intended(path: Path = BUGS_JSON) -> list[IntendedBehaviour]:
    """D133: the app's deliberate behaviour (bugs.json "intended"); [] when it lists none."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return [
        IntendedBehaviour(b["id"], b["page"], b["title"], b["description"])
        for b in data.get("intended", [])
    ]


def path_of(url: str) -> str:
    return urlsplit(url).path or "/"


def candidates_for(page_url: str, planted: list[PlantedBug]) -> list[PlantedBug]:
    """Planted bugs on the report's page; all of them if none is on that page.

    The page narrows the first question to the judge. It doesn't decide the match:
    `match_report` asks again with every planted bug when none of these fits.
    """
    on_page = [b for b in planted if b.page == path_of(page_url)]
    return on_page or planted


def judge_name(llm: LLMClient) -> str:
    """Who judged the matches, as "provider/model" (matching uses the client's cheap model)."""
    return f"{llm.provider}/{llm.cheap_model}"


def ask_judge(
    llm: LLMClient, report: Bug, candidates: list[PlantedBug]
) -> tuple[int | None, str, str | None]:
    """Ask the cheap model which of `candidates` the report describes: (bug id or None, reason,
    rule). An id that isn't one of the candidates counts as no match; a match whose rule isn't
    one of MATCH_RULES is recorded as "describes" (the plain case)."""
    listing = "\n".join(
        f"{b.id}. [{b.page}] {b.title}: {b.description}" + (f" Cause: {b.cause}" if b.cause else "")
        for b in candidates
    )
    prompt = (
        f"REPORT: {report.title}\nPage: {report.page_url}\n"
        f"Expected: {report.expected or '-'}\nActual: {report.actual or '-'}\n\n"
        f"KNOWN BUGS:\n{listing}"
    )
    answer = parse_json_object(llm.complete(prompt, system=MATCH_SYSTEM, cheap=True).text) or {}
    matched = as_bug_id(answer.get("match"))
    if matched not in {b.id for b in candidates}:
        matched = None
    rule = answer.get("rule") if answer.get("rule") in MATCH_RULES else "describes"
    reason = str(answer.get("reason") or "no clear answer")
    return matched, reason, (rule if matched is not None else None)


def bug_page_match(report: Bug, planted: list[PlantedBug]) -> PlantedBug | None:
    """D122.3: a deterministic finding on a planted broken link's target page, or a failed
    request to it, is that bug (the 404 page's markup is the broken link seen again)."""
    if getattr(report, "source", None) != "deterministic":
        return None
    failed = (getattr(report, "evidence", None) or {}).get("failed_requests") or []
    paths = {path_of(report.page_url)} | {path_of(f.get("url") or "") for f in failed}
    return next((b for b in planted if b.link_target and b.link_target in paths), None)


def ask_intended(
    llm: LLMClient, report: Bug, intended: list[IntendedBehaviour]
) -> tuple[str | None, str]:
    """D133: which intended behaviour the report describes, if any: (id or None, reason)."""
    listing = "\n".join(f"{b.id}. [{b.page}] {b.title}: {b.description}" for b in intended)
    prompt = (
        f"REPORT: {report.title}\nPage: {report.page_url}\n"
        f"Expected: {report.expected or '-'}\nActual: {report.actual or '-'}\n\n"
        f"INTENDED BEHAVIOUR:\n{listing}"
    )
    answer = parse_json_object(llm.complete(prompt, system=INTENDED_SYSTEM, cheap=True).text) or {}
    ids = {b.id.lower(): b.id for b in intended}
    # Judges copy the list's punctuation: "B4." or " b4 " is B4 (like 2.0 for 2, as_bug_id).
    matched = ids.get(str(answer.get("match") or "").strip().rstrip(".:").lower())
    return matched, str(answer.get("reason") or "no clear answer")


def match_report(
    llm: LLMClient,
    run_id: str,
    report: Bug,
    planted: list[PlantedBug],
    intended: list[IntendedBehaviour] | None = None,
) -> MatchDecision:
    """Match a report to a planted bug: the bugs on its page first, then every planted bug.

    The second round catches a bug seen on another page than bugs.json lists (a $NaN price
    from the product list showing up in the cart). It only runs when the first found nothing.
    D133: a report that matches no planted bug is then checked against `intended`.
    """
    if bug := bug_page_match(report, planted):
        return MatchDecision(
            run_id=run_id,
            report=report.title,
            page=path_of(report.page_url),
            candidates=[bug.id],
            matched=bug.id,
            reason=f"a deterministic finding on {bug.link_target}, bug {bug.id}'s broken link",
            rule="bug_page",
        )
    candidates = candidates_for(report.page_url, planted)
    matched, reason, rule = ask_judge(llm, report, candidates)
    if matched is None and len(candidates) < len(planted):
        candidates = planted
        matched, reason, rule = ask_judge(llm, report, candidates)
    decision = MatchDecision(
        run_id=run_id,
        report=report.title,
        page=path_of(report.page_url),
        candidates=sorted(b.id for b in candidates),
        matched=matched,
        reason=reason,
        rule=rule,
    )
    if matched is None and intended:
        decision.intended, why = ask_intended(llm, report, intended)
        if decision.intended:
            decision.reason, decision.rule = why, "intended"
    return decision


def as_bug_id(value) -> int | None:
    """The model's "match" as an int: models write 2, 2.0 or "2" for the same answer."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def score(
    buggy: dict[str, list[MatchDecision]],
    clean_reports: dict[str, int],
    planted: list[PlantedBug],
    costs: list[float],
    durations: list[float],
    provider: str,
    model: str,
    git_commit: str,
    judge: str = "",
    clean_before: dict[str, int] | None = None,
    reviewer: str = "",
    estimated_costs: dict[str, float] | None = None,
    clean_intended: list[MatchDecision] | None = None,
) -> BenchmarkScores:
    """Compute the scores from match decisions (one list per buggy run).

    Only reports that survived verification (stage "verified") count for:
    recall: average over buggy runs of (distinct planted bugs found / planted bugs).
    ai_recall: the same over the bugs that need judgement only (detection "agent"): the
    deterministic checks find the others for free, whichever model runs.
    precision: matched reports / reported reports, over all buggy runs.
    false_alarms: average number of reports per clean run.

    What verification did: recall_before / ai_recall_before count every report but
    duplicates; correct_but_discarded is how many discarded reports matched a planted bug (if
    it's high, verification is too strict); false_alarms_before uses `clean_before` (reports
    per clean run before verification); `verification` holds the counts per stage.

    `estimated_costs` (run id → API-equivalent cost, buggy and clean runs): the average per run,
    and the buggy runs' total over the planted bugs they verified (each run's distinct bugs
    counted, as recall does). None when not measured or nothing was verified.
    """
    kept = {run: [d for d in ds if d.stage == "verified"] for run, ds in buggy.items()}
    seen = {run: [d for d in ds if d.stage != "duplicate"] for run, ds in buggy.items()}

    def recall_over(bugs: list[PlantedBug], runs: dict) -> list[float]:
        ids = {b.id for b in bugs}
        if not ids:
            return []
        return [len({d.matched for d in ds} & ids) / len(ids) for ds in runs.values()]

    def mean(values) -> float:
        values = list(values)
        return sum(values) / len(values) if values else 0.0

    ai_bugs = [b for b in planted if b.detection == "agent"]
    all_decisions = [d for ds in kept.values() for d in ds]
    # D133: a verified report of intended behaviour counts neither for nor against precision.
    counted = [d for d in all_decisions if not d.intended]
    matched = sum(1 for d in counted if d.matched is not None)
    per_bug = {
        b.id: {
            "title": b.title,
            "found_runs": sum(1 for ds in kept.values() if any(d.matched == b.id for d in ds)),
            "detection": b.detection,
        }
        for b in planted
    }
    every = [d for ds in buggy.values() for d in ds]
    discarded = [d for d in every if d.stage in DISCARD_STAGES]
    reasons = Counter(
        d.stage if d.stage != "could_not_replay" else (d.failure_kind or "unknown")
        for d in discarded
    )
    bugs_lost = sum(
        len({d.matched for d in seen[run]} - {d.matched for d in kept[run]} - {None})
        for run in buggy
    )
    verification = {
        "reported": len(every),
        "verified": len(all_decisions),
        "duplicates": sum(1 for d in every if d.stage == "duplicate"),
        # Run 9: deep-mode findings nothing could check; neither verified nor discarded.
        "unverified": sum(1 for d in every if d.stage == "unverified"),
        # Run 10: a paused run's candidates verification hasn't reached yet.
        "pending": sum(1 for d in every if d.stage == "pending"),
        "discarded_at_replay": len(discarded),
        "discard_reasons": dict(sorted(reasons.items())),
        "bugs_lost": bugs_lost,
        "intended": len(all_decisions) - len(counted),
    }
    clean_before = clean_reports if clean_before is None else clean_before
    avg_estimate, per_bug_estimate = estimated_cost(estimated_costs, kept, planted)
    found_runs = [{d.matched for d in ds if d.matched is not None} for ds in kept.values()]
    intervals = {
        "ai_recall": recall_interval(found_runs, {b.id for b in ai_bugs}),
        "recall": recall_interval(found_runs, {b.id for b in planted}),
    }
    return BenchmarkScores(
        provider=provider,
        model=model,
        git_commit=git_commit,
        runs_buggy=len(buggy),
        recall=mean(recall_over(planted, kept)),
        ai_recall=mean(recall_over(ai_bugs, kept)),
        precision=matched / len(counted) if counted else 0.0,
        false_alarms=mean(clean_reports.values()),
        avg_cost_usd=sum(costs) / len(costs) if costs else 0.0,
        avg_duration_s=sum(durations) / len(durations) if durations else 0.0,
        per_bug=per_bug,
        decisions=every,
        judge=judge,
        reviewer=reviewer,
        recall_before=mean(recall_over(planted, seen)),
        ai_recall_before=mean(recall_over(ai_bugs, seen)),
        false_alarms_before=mean(clean_before.values()),
        correct_but_discarded=sum(1 for d in discarded if d.matched is not None),
        verification=verification,
        avg_estimated_cost_usd=avg_estimate,
        estimated_cost_per_verified_bug=per_bug_estimate,
        intervals=intervals,
        clean_intended=list(clean_intended or []),
    )


def intervals_from_details(details: list[dict], planted: list[PlantedBug], which: str) -> dict:
    """Recall intervals from saved results (their `details`), pooled over all of them: "shop"
    uses runs["buggy"] and decisions, "holdout" runs["holdout_buggy"] and holdout.decisions.
    Only verified reports count, as in score(). For results saved before run 8 and for
    benchmarks split into parts (run 8, N3)."""
    found: dict[str, set[int]] = {}
    for d in details:
        runs = (d.get("runs") or {}).get("buggy" if which == "shop" else "holdout_buggy") or []
        part = d if which == "shop" else (d.get("holdout") or {})
        for run_id in runs:
            found.setdefault(run_id, set())
        for decision in part.get("decisions") or []:
            if decision.get("stage", "verified") == "verified" and decision.get("matched"):
                if decision["run_id"] in found:
                    found[decision["run_id"]].add(decision["matched"])
    runs = list(found.values())
    return {
        "ai_recall": recall_interval(runs, {b.id for b in planted if b.detection == "agent"}),
        "recall": recall_interval(runs, {b.id for b in planted}),
    }


def estimated_cost(
    costs: dict[str, float] | None, kept: dict[str, list], planted: list[PlantedBug]
) -> tuple[float | None, float | None]:
    """(average API-equivalent cost per run, buggy runs' cost per verified planted bug)."""
    if not costs:
        return None, None
    ids = {b.id for b in planted}
    verified = sum(len({d.matched for d in ds} & ids) for ds in kept.values())
    buggy_cost = sum(costs.get(run, 0.0) for run in kept)
    return sum(costs.values()) / len(costs), (buggy_cost / verified if verified else None)


def check_pinned_models(clients: list) -> None:
    """A claude-cli benchmark must name its models by full ID: an alias ("sonnet") moves to a
    newer model without notice, and the result would no longer say which model ran (run 6)."""
    from worker.llm.claude_cli import is_pinned_model_id

    for client in clients:
        if client is None or client.provider != "claude-cli":
            continue
        for model in (client.agent_model, client.cheap_model):
            if not is_pinned_model_id(model):
                raise ValueError(
                    f"claude-cli model {model!r} is an alias: set CLAUDE_CLI_MODEL / "
                    "CLAUDE_CLI_CHEAP_MODEL (or REVIEWER_MODEL) to a full ID like claude-sonnet-5-5"
                )


def stop_reason(session: Session, run_ids: list[str], cap_usd: float) -> str | None:
    """Why a benchmark must stop now, or None: a claude-cli usage limit (or a call paid from
    credits) in this process, or the runs' API-equivalent cost reaching BENCH_MAX_COST_USD."""
    from worker.llm.claude_cli import limit_reached

    if why := limit_reached():
        return f"claude-cli stopped: {why}"
    runs = session.query(Run).filter(Run.id.in_(run_ids)).all()
    if paused := [r for r in runs if r.status == "paused"]:
        return f"a deep run paused on a usage limit ({paused[0].paused_reason})"
    spent = sum(r.estimated_cost_usd for r in session.query(Run).filter(Run.id.in_(run_ids)))
    if cap_usd > 0 and spent >= cap_usd:
        return f"estimated cost cap reached (${spent:.2f} of ${cap_usd:.2f}, API-equivalent)"
    return None


def stop_queued(session: Session, run_ids: list[str], reason: str) -> int:
    """Stop the benchmark's runs that haven't started; returns how many."""
    from worker.db.models import RunStatus
    from worker.queue import transition

    queued = session.query(Run).filter(Run.id.in_(run_ids), Run.status == RunStatus.QUEUED).all()
    for run in queued:
        transition(run, RunStatus.STOPPED, error=f"not started: benchmark stopped ({reason})")
    session.commit()
    return len(queued)


def reported_models(session: Session, run_ids: list[str]) -> list[str]:
    """Every model the providers reported for these runs' calls (steps.model), sorted."""
    from worker.db.models import Step

    rows = (
        session.query(Step.model)
        .filter(Step.run_id.in_(run_ids), Step.model.is_not(None))
        .distinct()
        .all()
    )
    return sorted(model for (model,) in rows)


def stage_of(bug) -> tuple[str, str | None]:
    """How verification ended for a stored bug: (stage, failure kind). See MatchDecision."""
    if bug.duplicate_of_id is not None:
        return "duplicate", None
    if bug.status == "unverified":  # run 9: nothing could check it; never counted as found
        return "unverified", None
    run = getattr(bug, "run", None)
    if bug.status == "candidate" and run is not None and run.status == "paused":
        # Run 10: the run paused before verification reached it; it counts once the run is
        # resumed and verified (OPEN_QUESTIONS 9).
        return "pending", None
    if bug.status != "dismissed":
        return "verified", None
    reason = bug.dismiss_reason or ""
    if reason.startswith("reviewer:"):
        return "reviewer_said_no", None
    if reason.startswith(("could not replay", "not reproduced: couldn't reach")):
        kind = ((bug.evidence or {}).get("replay_failure") or {}).get("kind", "unknown")
        return "could_not_replay", kind
    return "judge_said_no", None


def reviewer_of(runs: list) -> str:
    """ "provider/model" of the reviewer tier the runs used ("" for none): part of the settings
    a benchmark result is recorded with, like the judge."""
    for run in runs:
        if run.reviewer_model:
            return f"{run.reviewer_provider}/{run.reviewer_model}"
    return ""


def git_commit() -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True
        )
        return out.stdout.strip() or "unknown"
    except OSError:
        return "unknown"


def benchmark_workspace(session: Session) -> Workspace:
    workspace = session.query(Workspace).filter_by(slug=BENCHMARK_SLUG).one_or_none()
    if workspace is None:
        workspace = Workspace(name="Benchmark", slug=BENCHMARK_SLUG)
        session.add(workspace)
        session.commit()
    return workspace


def queue_runs(
    session: Session, workspace_id, urls: list[str], mode: str, engine: str = "loop"
) -> list[str]:
    """`engine`: "loop" (the current agent) or "deep" (run 9, always interactive)."""
    ids = []
    for url in urls:
        mode = "interactive" if engine == "deep" else mode
        run = Run(workspace_id=workspace_id, target_url=url, mode=mode, focus=None, engine=engine)
        session.add(run)
        session.commit()
        ids.append(str(run.id))
    return ids


def wait_for(sessions: sessionmaker[Session], run_ids: list[str], process) -> list[Run]:
    """Process queued runs in this process until all of ours are final (another worker may
    take some; then we wait for it)."""
    while True:
        with sessions() as session:
            runs = [session.get(Run, run_id) for run_id in run_ids]
            if all(run.status in FINAL or run.status == "paused" for run in runs):
                return runs
        if not process():
            time.sleep(1)


def report_bugs(session: Session, run_id: str) -> list[Bug]:
    """What the run reports to the user: every bug that wasn't dismissed or suppressed."""
    return (
        session.query(Bug)
        .filter(
            Bug.run_id == run_id,
            Bug.status.not_in(("dismissed", "unverified")),
            Bug.suppressed.is_(False),
        )
        .order_by(Bug.created_at)
        .all()
    )


def print_scores(scores: BenchmarkScores) -> None:
    print()
    print(
        f"Benchmark {scores.benchmark_version} · {scores.provider} · {scores.model}"
        f" · commit {scores.git_commit}"
    )
    if scores.rescore_commit:
        print(f"  rescored at    {scores.rescore_commit}")
    print(f"  judge          {scores.judge or 'not recorded'}")
    _print_set("demo shop", scores)
    if scores.holdout:
        _print_set("holdout app (apps/demo2, never tuned against)", scores.holdout)
    print(f"  avg cost       ${scores.avg_cost_usd:.3f}  (charged)")
    if scores.reported_models:
        print(f"  models (as reported by the provider) {', '.join(scores.reported_models)}")
    print(f"  avg duration   {scores.avg_duration_s:.0f} s")


def _print_estimates(scores: BenchmarkScores) -> None:
    if scores.avg_estimated_cost_usd is None:
        return
    per_bug = scores.estimated_cost_per_verified_bug
    print(f"  est. API cost / run           ${scores.avg_estimated_cost_usd:.3f}")
    print(
        "  est. API cost / verified bug  "
        + (f"${per_bug:.3f}" if per_bug is not None else "- (no verified planted bug)")
    )
    print("  (estimates: list-price cost of the calls' token counts, not a charge)")


def _print_set(name: str, scores: BenchmarkScores) -> None:
    print()
    print(f"  {name}: {scores.runs_buggy} buggy runs")
    print(f"  AI-only recall {scores.ai_recall:.0%}  (bugs that need judgement, found per run)")
    print(f"  recall         {scores.recall:.0%}  (all planted bugs, incl. the free checks)")
    if scores.intervals:
        print("  95% interval   AI-only " + fmt(scores.intervals["ai_recall"]))
        print("                 all     " + fmt(scores.intervals["recall"]))
    print(f"  precision      {scores.precision:.0%}  (reports that matched a planted bug)")
    print(f"  false alarms   {scores.false_alarms:.1f}  (reports per run on the clean build)")
    buggy_intended = [d.intended for d in scores.decisions if d.intended and d.stage == "verified"]
    clean_intended = [d.intended for d in scores.clean_intended]
    if buggy_intended or clean_intended:
        which = ", ".join(sorted(set(buggy_intended + clean_intended)))
        print(  # D133: deliberate behaviour, neither found nor a false alarm
            f"  intended       {len(buggy_intended)} buggy, {len(clean_intended)} clean"
            f"  (deliberate behaviour, not counted: {which})"
        )
    funnel = scores.verification
    if funnel:
        reasons = ", ".join(f"{k} {n}" for k, n in funnel["discard_reasons"].items()) or "none"
        print(
            f"  verification   reported {funnel['reported']} → verified {funnel['verified']}"
            f" (duplicates {funnel['duplicates']},"
            f" discarded at replay {funnel['discarded_at_replay']}"
            # Deep mode only (run 9): findings nothing could check; (run 10) a paused run's
            # candidates verification hasn't reached.
            + (f", unverified {funnel['unverified']}" if funnel.get("unverified") else "")
            + (f", pending {funnel['pending']}" if funnel.get("pending") else "")
            + ")"
        )
        print(f"  discarded because       {reasons}")
        print(
            f"  correct but discarded  {scores.correct_but_discarded}"
            f"  (discarded reports that match a planted bug; {funnel['bugs_lost']} bug(s) lost)"
        )
        print(
            f"  recall before verification {scores.recall_before:.0%},"
            f" AI-only {scores.ai_recall_before:.0%}"
        )
        print(f"  false alarms before verification {scores.false_alarms_before:.1f}")
    _print_estimates(scores)
    print("  per bug (found in N of the buggy runs):")
    for bug_id, info in scores.per_bug.items():
        mark = "✓" if info["found_runs"] else "·"
        kind = "AI " if info.get("detection") == "agent" else "det"
        line = f"   {mark} {kind} {bug_id:>2}. {info['title']}"
        print(f"{line}  [{info['found_runs']}/{scores.runs_buggy}]")


def verification_details(scores: BenchmarkScores) -> dict:
    """What verification did, as saved in the result's details (no columns: nothing sorts or
    filters on these; the leaderboard reads them from the row it already loads)."""
    return {
        **scores.verification,
        "recall_before": scores.recall_before,
        "ai_recall_before": scores.ai_recall_before,
        "false_alarms_before": scores.false_alarms_before,
        "correct_but_discarded": scores.correct_but_discarded,
    }


def all_reports(session: Session, run_id: str) -> list[Bug]:
    """Every bug the run produced, including the ones verification dismissed."""
    return session.query(Bug).filter(Bug.run_id == run_id).order_by(Bug.created_at).all()


def staged_match(
    llm: LLMClient,
    run_id: str,
    report: Bug,
    planted: list[PlantedBug],
    intended: list[IntendedBehaviour] | None = None,
):
    """match_report plus how verification ended for the report. Duplicates aren't matched:
    the report they duplicate already is, and they would only cost judge calls."""
    stage, kind = stage_of(report)
    if stage == "duplicate":
        decision = MatchDecision(run_id, report.title, path_of(report.page_url), [], None, "")
    else:
        decision = match_report(llm, run_id, report, planted, intended)
    decision.stage, decision.failure_kind = stage, kind
    return decision


def save_scores(
    session: Session, scores: BenchmarkScores, run_ids: dict, extra: dict | None = None
) -> BenchmarkResult:
    """Save a result. `extra` goes into details (an incomplete benchmark: "invalid", which
    keeps it off the leaderboard, and "incomplete")."""
    data = asdict(scores)
    holdout = scores.holdout
    details = {
        "per_bug": {str(k): v for k, v in data["per_bug"].items()},
        "decisions": data["decisions"],
        "runs": run_ids,
        "judge": scores.judge,
        "reviewer": scores.reviewer or None,
        "verification": verification_details(scores),
        "reported_models": scores.reported_models,
        "intervals": scores.intervals,
        "clean_intended": [asdict(d) for d in scores.clean_intended],
        **(extra or {}),
    }
    if holdout:
        details["holdout"] = {
            "per_bug": {str(k): v for k, v in asdict(holdout)["per_bug"].items()},
            "decisions": asdict(holdout)["decisions"],
            "verification": verification_details(holdout),
            "avg_estimated_cost_usd": holdout.avg_estimated_cost_usd,
            "estimated_cost_per_verified_bug": holdout.estimated_cost_per_verified_bug,
            "intervals": holdout.intervals,
        }
    result = BenchmarkResult(
        provider=scores.provider,
        model=scores.model,
        git_commit=scores.git_commit,
        runs_buggy=scores.runs_buggy,
        recall=scores.recall,
        precision=scores.precision,
        false_alarms=scores.false_alarms,
        avg_cost_usd=scores.avg_cost_usd,
        avg_duration_s=scores.avg_duration_s,
        ai_recall=scores.ai_recall,
        holdout_runs_buggy=holdout.runs_buggy if holdout else None,
        holdout_recall=holdout.recall if holdout else None,
        holdout_ai_recall=holdout.ai_recall if holdout else None,
        holdout_precision=holdout.precision if holdout else None,
        holdout_false_alarms=holdout.false_alarms if holdout else None,
        judge=scores.judge or None,
        rescore_commit=scores.rescore_commit,
        avg_estimated_cost_usd=scores.avg_estimated_cost_usd,
        estimated_cost_per_verified_bug=scores.estimated_cost_per_verified_bug,
        benchmark_version=scores.benchmark_version,
        details=details,
    )
    session.add(result)
    session.commit()
    return result


def score_set(
    session, judge, buggy_ids, clean_ids, planted, commit, intended=None
) -> BenchmarkScores:
    """Match the buggy runs' reports to `planted` and score them with the clean runs.

    D133: with `intended` (the app's deliberate behaviour), each clean-build report is checked
    against it, and the ones that match aren't counted as false alarms (listed apart)."""
    intended = intended or []
    finished = [run for run_id in buggy_ids + clean_ids if (run := session.get(Run, run_id))]
    buggy = {
        run_id: [
            staged_match(judge, run_id, bug, planted, intended)
            for bug in all_reports(session, run_id)
        ]
        for run_id in buggy_ids
    }
    clean_intended: list[MatchDecision] = []
    clean: dict[str, int] = {}
    for run_id in clean_ids:
        reports = report_bugs(session, run_id)
        for bug in reports if intended else []:
            behaviour, why = ask_intended(judge, bug, intended)
            if behaviour:
                clean_intended.append(
                    MatchDecision(
                        run_id, bug.title, path_of(bug.page_url), [], None, why,
                        rule="intended", intended=behaviour,
                    )
                )  # fmt: skip
        listed = sum(1 for d in clean_intended if d.run_id == run_id)
        clean[run_id] = len(reports) - listed
    clean_before = {
        run_id: sum(1 for bug in all_reports(session, run_id) if bug.duplicate_of_id is None)
        for run_id in clean_ids
    }
    durations = [
        (run.finished_at - run.started_at).total_seconds()
        for run in finished
        if run.started_at and run.finished_at
    ]
    first = finished[0] if finished else None
    return score(
        buggy,
        clean,
        planted,
        costs=[run.cost_usd for run in finished],
        durations=durations,
        provider=(first.provider if first else None) or judge.provider,
        model=(first.model if first else None) or judge.agent_model,
        git_commit=commit,
        judge=judge_name(judge),
        clean_before=clean_before,
        reviewer=reviewer_of(finished),
        estimated_costs={str(run.id): run.estimated_cost_usd for run in finished},
        clean_intended=clean_intended,
    )
