"""Re-score saved results with the matcher's current rules (run 10, the owner's rules a–c, D122).

`uv run worker rescore-all --out FILE` re-matches every saved benchmark result's reports and
every real-world row, and writes what changed. Nothing in the database is changed: a re-score
is a comparison, not a new measurement (OPEN_QUESTIONS 13).

Only the matching may change, so each result is scored against the bugs.json of the commit its
runs were made on (bug 13 didn't exist before run 4). The run-10 fields (a broken link's
target, a real-world bug's root cause) come from today's file, by bug id.

For every decision that changed, the judge is asked once more with the old prompt. If the old
prompt now gives the new answer too, the change is the judge's own noise, not the rules.
"""

import json
import subprocess
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from worker.benchmark import (
    BUGS_JSON,
    HOLDOUT_BUGS_JSON,
    PlantedBug,
    all_reports,
    as_bug_id,
    load_intended,
    load_planted,
    path_of,
    score_set,
    staged_match,
)
from worker.config import REPO_ROOT
from worker.db.models import BenchmarkResult, Bug, Run
from worker.llm import LLMClient
from worker.verify import parse_json_object

# The matcher's prompt before run 10, kept only to tell a rule change from judge noise.
OLD_MATCH_SYSTEM = """You match bug reports from an automated tester to a list of known, planted \
bugs. Decide which known bug (if any) the report describes. The report must describe the same \
underlying problem, not just the same page. Answer with only JSON:
{"match": <known bug id or null>, "reason": "one sentence"}"""

REALWORLD = REPO_ROOT / "apps" / "realworld"


def planted_at(commit: str, path: Path) -> list[PlantedBug]:
    """bugs.json as it was at `commit`, with today's run-10 fields (cause, link_target) by id.
    Today's file when the commit can't be read."""
    today = {b.id: b for b in load_planted(path)}
    relative = path.relative_to(REPO_ROOT).as_posix()
    shown = subprocess.run(
        ["git", "show", f"{commit}:{relative}"], cwd=REPO_ROOT, capture_output=True, text=True
    )
    if shown.returncode != 0:
        return list(today.values())
    old = json.loads(shown.stdout)["bugs"]
    return [
        PlantedBug(
            b["id"],
            b["page"],
            b["title"],
            b["description"],
            b.get("detection", "agent"),
            cause=today[b["id"]].cause if b["id"] in today else "",
            link_target=today[b["id"]].link_target if b["id"] in today else None,
        )
        for b in old
    ]


def keyed(decisions: list[dict]) -> dict[tuple, dict]:
    """Decisions by (run, report title, n-th time that title appears in the run)."""
    seen: Counter = Counter()
    out = {}
    for d in decisions:
        key = (d["run_id"], d["report"])
        out[(*key, seen[key])] = d
        seen[key] += 1
    return out


@dataclass
class Change:
    run_id: str
    report: str
    stage: str
    before: int | None
    after: int | None
    rule: str | None
    reason: str
    cause: str = ""  # "rules" or "judge noise", filled by classify


def changed_decisions(before: list[dict], after: list[dict]) -> list[Change]:
    """Decisions whose match differs; a report only in one list counts as unmatched there."""
    old, new = keyed(before), keyed(after)
    changes = []
    for key in sorted(set(old) | set(new), key=str):
        a, b = old.get(key, {}), new.get(key, {})
        if a.get("matched") != b.get("matched"):
            changes.append(
                Change(
                    run_id=key[0],
                    report=key[1],
                    stage=b.get("stage") or a.get("stage") or "",
                    before=a.get("matched"),
                    after=b.get("matched"),
                    rule=b.get("rule"),
                    reason=b.get("reason") or "",
                )
            )
    return changes


def old_prompt_answer(judge: LLMClient, report: Bug, candidates: list[PlantedBug]) -> int | None:
    """The old prompt's match today, for the same candidates the new decision had."""
    listing = "\n".join(f"{b.id}. [{b.page}] {b.title}: {b.description}" for b in candidates)
    prompt = (
        f"REPORT: {report.title}\nPage: {report.page_url}\n"
        f"Expected: {report.expected or '-'}\nActual: {report.actual or '-'}\n\n"
        f"KNOWN BUGS:\n{listing}"
    )
    answer = parse_json_object(judge.complete(prompt, system=OLD_MATCH_SYSTEM, cheap=True).text)
    matched = as_bug_id((answer or {}).get("match"))
    return matched if matched in {b.id for b in candidates} else None


def cause_of(change: Change, old_today: int | None) -> str:
    """ "rules" when only the new rules give the new answer; "judge noise" when the old prompt
    gives it today too; the deterministic bug-page rule is always the rules."""
    if change.rule == "bug_page":
        return "rules"
    return "judge noise" if old_today == change.after else "rules"


def classify(session: Session, judge: LLMClient, changes: list[Change], planted) -> None:
    """Ask the old prompt about each changed decision (one call each) and fill `cause`."""
    by_run: dict[str, list[Bug]] = defaultdict(list)
    for change in changes:
        if change.run_id not in by_run:
            by_run[change.run_id] = all_reports(session, change.run_id)
    for change in changes:
        if change.rule == "bug_page":
            change.cause = "rules"
            continue
        report = next((r for r in by_run[change.run_id] if r.title == change.report), None)
        if report is None:
            change.cause = "report not found"
            continue
        on_page = [b for b in planted if b.page == path_of(report.page_url)] or planted
        candidates = planted if change.after not in {b.id for b in on_page} else on_page
        change.cause = cause_of(change, old_prompt_answer(judge, report, candidates))


def summary(scores) -> dict:
    return {
        "recall": scores.recall,
        "ai_recall": scores.ai_recall,
        "precision": scores.precision,
        "false_alarms": scores.false_alarms,
    }


def before_of(result: BenchmarkResult) -> dict:
    shop = {
        "recall": result.recall,
        "ai_recall": result.ai_recall,
        "precision": result.precision,
        "false_alarms": result.false_alarms,
    }
    holdout = None
    if result.holdout_recall is not None:
        holdout = {
            "recall": result.holdout_recall,
            "ai_recall": result.holdout_ai_recall,
            "precision": result.holdout_precision,
            "false_alarms": result.holdout_false_alarms,
        }
    return {"shop": shop, "holdout": holdout}


def engine_of(session: Session, runs: dict) -> str:
    """ "deep" or "loop": the engine of the result's first run."""
    for ids in runs.values():
        for run_id in ids:
            if run := session.get(Run, run_id):
                return run.engine or "loop"
    return "loop"


def rescore_runs(
    session: Session,
    judge: LLMClient,
    buggy: list[str],
    clean: list[str],
    commit: str,
    path: Path = BUGS_JSON,
) -> dict:
    """Scores of a set of runs that has no saved result (run 9's first deep evaluation)."""
    planted, intended = planted_at(commit, path), load_intended(path)  # D133: today's list
    return summary(score_set(session, judge, buggy, clean, planted, commit, intended))


def rescore_result(session: Session, judge: LLMClient, result: BenchmarkResult) -> dict:
    """Re-match one saved result's runs; its scores before and after, and what changed."""
    runs = result.details.get("runs") or {}
    out = {
        "result": str(result.id),
        "date": result.created_at.date().isoformat(),
        "commit": result.git_commit,
        "model": result.model,
        "provider": result.provider,
        "version": result.benchmark_version,
        "engine": engine_of(session, runs),
        "before": before_of(result),
        "after": {},
        "changes": {},
    }
    sets = [("shop", "buggy", "clean", BUGS_JSON, result.details.get("decisions") or [])]
    if runs.get("holdout_buggy"):
        old = (result.details.get("holdout") or {}).get("decisions") or []
        sets.append(("holdout", "holdout_buggy", "holdout_clean", HOLDOUT_BUGS_JSON, old))
    for name, buggy_key, clean_key, path, old_decisions in sets:
        planted = planted_at(result.git_commit, path)
        scores = score_set(
            session,
            judge,
            runs.get(buggy_key, []),
            runs.get(clean_key, []),
            planted,
            result.git_commit,
            load_intended(path),  # D133: today's list, like today's matcher rules
        )
        new_decisions = [{**d.__dict__} for d in scores.decisions]
        changes = changed_decisions(old_decisions, new_decisions)
        classify(session, judge, changes, planted)
        out["after"][name] = summary(scores)
        out["changes"][name] = [c.__dict__ for c in changes]
    return out


def rescore_realworld_row(session: Session, judge: LLMClient, row: dict, bugs: dict) -> dict:
    """Re-match one results.jsonl row's runs against its bug (today's text, with its cause)."""
    bug = bugs[row["bug"]]
    planted = [
        PlantedBug(
            1, bug["page"], bug["title"], bug["description"], "agent", cause=bug.get("cause", "")
        )
    ]
    runs = []
    for run in row["runs"]:
        reports = all_reports(session, run["run"])
        decisions = [staged_match(judge, run["run"], r, planted) for r in reports]
        found = any(d.matched == 1 and d.stage == "verified" for d in decisions)
        before = run["outcome"]
        after = "found" if found else ("reached" if before == "reached" else "never")
        if before == "found" and not found:
            after = "reached"  # a found run reached the bug's trigger by construction
        # results.jsonl names a report's title "title"; decisions name it "report".
        old = keyed([{**r, "report": r["title"], "run_id": run["run"]} for r in run["reports"]])
        new = keyed([{**d.__dict__} for d in decisions])
        changes = changed_decisions(list(old.values()), list(new.values()))
        classify(session, judge, changes, planted)
        runs.append(
            {
                "run": run["run"],
                "before": before,
                "after": after,
                "changes": [c.__dict__ for c in changes],
            }
        )
    return {
        "bug": row["bug"],
        "date": row["date"][:10],
        "engine": row.get("engine", "loop"),
        "model": row["model"],
        "commit": row["commit"],
        "runs": runs,
    }


def realworld_rows() -> list[dict]:
    lines = (REALWORLD / "results.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def realworld_bugs() -> dict:
    data = json.loads((REALWORLD / "bugs.json").read_text(encoding="utf-8"))
    return {b["id"]: b for b in data["bugs"]}
