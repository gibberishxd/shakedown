"""Worker entry point.

uv run worker             poll the run queue forever (what `npm run dev` starts)
uv run worker --once      process at most one queued run, then exit
uv run worker scan URL    passive scan without the database; writes reports/<time>/report.json
uv run worker bench       benchmark: N runs on the buggy shop + 1 on the clean shop, scored
uv run worker reverify ID replay an old run's agent reports again (read-only); --judge asks
                          the pinned judge model too; --status dismissed: only those reports;
                          every replay plan's verdict is printed
uv run worker export ID --out FILE   a run's findings as JSON (read-only); --data-dir DIR where
                          its screenshots are (default DATA_DIR)
uv run worker run-local URL          one interactive run of an app on localhost (DEV_MODE=true);
                          --viewport WxH, --data-dir DIR for its screenshots, --export FILE,
                          --engine deep [--model claude-opus-5-5] for deep mode (run 9)
uv run worker resume ID   queue a paused deep run again and process it (--export FILE)
uv run worker make-admin EMAIL        let a user see usage across workspaces (/admin/usage)
uv run worker set-plan SLUG PLAN      put a workspace on a plan (free, team, business)
Operator commands (bench, reverify, export, run-local, backfill-fingerprints, make-admin, set-plan)
use the admin connection (DATABASE_URL); the worker loop uses its own role (WORKER_DATABASE_URL).
"""

import argparse
import json
import logging
import os
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker

from worker.admin import make_platform_admin, set_plan
from worker.benchmark import (
    BUGS_JSON,
    HOLDOUT_BUGS_JSON,
    BenchmarkScores,
    benchmark_workspace,
    check_pinned_models,
    git_commit,
    judge_name,
    load_intended,
    load_planted,
    print_scores,
    queue_runs,
    reported_models,
    save_scores,
    score_set,
    stop_queued,
    stop_reason,
)
from worker.config import REPO_ROOT, Settings, get_settings
from worker.db.models import BenchmarkResult, Run
from worker.db.session import make_engine, make_session_factory
from worker.execute import make_execute
from worker.llm import LLMClient, make_client, make_judge, make_reviewer
from worker.login_checks import process_login_check
from worker.logs import JsonFormatter
from worker.model_configs import client_for_run
from worker.queue import FINAL, recover_expired_leases, recover_stale_runs
from worker.report import write_report
from worker.retention import apply_retention
from worker.runner import LEASE_S, ExecuteFn, process_next
from worker.safety.secrets import RedactingFilter
from worker.scan import passive_scan
from worker.storage import LocalStorage, make_storage
from worker.triage import backfill_fingerprints
from worker.webhooks import deliver_due

POLL_INTERVAL_S = 1.0
RETENTION_EVERY_S = 3600  # delete expired screenshots and steps once an hour
STALE_GRACE_S = 300

log = logging.getLogger("worker")


def setup_logging(known_secrets: tuple[str, ...]) -> None:
    logging.basicConfig(level=logging.INFO, format="[worker] %(levelname)s %(message)s")
    for handler in logging.getLogger().handlers:
        handler.addFilter(RedactingFilter(known_secrets))  # rule 6.6: no secrets in logs
        if os.environ.get("LOG_FORMAT") == "json":  # production: one JSON object per line
            handler.setFormatter(JsonFormatter())


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="worker", description="Shakedown worker")
    parser.add_argument("--once", action="store_true", help="process at most one run, then exit")
    sub = parser.add_subparsers(dest="command")
    scan = sub.add_parser("scan", help="passive scan of a URL, report written to disk")
    scan.add_argument("url")
    scan.add_argument("--out", type=Path, help="output folder (default: reports/<timestamp>)")
    bench = sub.add_parser("bench", help="score the agent against the demo shop's planted bugs")
    bench.add_argument("--runs", type=int, default=3, help="runs on the buggy shop (default 3)")
    bench.add_argument(
        "--holdout-runs",
        type=int,
        default=2,
        help="runs on the buggy holdout app, apps/demo2 (default 2; 0 skips the holdout)",
    )
    bench.add_argument("--mode", choices=["interactive", "passive"], default="interactive")
    bench.add_argument(
        "--engine",
        choices=["loop", "deep"],
        default="loop",
        help="the agent: the current loop (default) or deep mode (run 9)",
    )
    bench.add_argument(
        "--specs",
        action="store_true",
        help="give the holdout app's runs the owner's specs (apps/demo2/specs.md; run 7, M3)",
    )
    bench.add_argument(
        "--flows",
        action="store_true",
        help="give the shop's runs its three critical flows (run 7, M4)",
    )
    bench.add_argument(
        "--holdout-first",
        action="store_true",
        help="run the holdout app before the shop (judge a change on the holdout first)",
    )
    bench.add_argument(
        "--rescore", action="store_true", help="re-match the latest benchmark's runs, no new runs"
    )
    rescore = sub.add_parser(
        "rescore-all",
        help="re-match every saved result and real-world row with today's matcher (run 10)",
    )
    rescore.add_argument("--out", type=Path, required=True, help="the JSON file to write")
    rescore.add_argument(
        "--realworld-only", action="store_true", help="only the real-world rows (results.jsonl)"
    )
    rescore.add_argument(
        "--resume", action="store_true", help="keep what --out already holds, do the rest"
    )
    rescore.add_argument(
        "--extra",
        action="append",
        default=[],
        help="a run set with no saved result: LABEL:COMMIT:BUGGY_ID,...:CLEAN_ID,...",
    )
    scored = sub.add_parser(
        "score-runs",
        help="score finished runs against a demo app's bugs.json, read-only (run 10)",
    )
    scored.add_argument("--buggy", required=True, help="buggy-build run ids, comma-separated")
    scored.add_argument("--clean", default="", help="clean-build run ids, comma-separated")
    scored.add_argument("--holdout", action="store_true", help="the holdout app (apps/demo2)")
    scored.add_argument("--out", type=Path, help="also write the scores to a JSON file")
    again = sub.add_parser("reverify", help="replay an old run's agent reports (read-only)")
    again.add_argument("run_id", help="the run's id (a unique prefix is enough)")
    again.add_argument("--judge", action="store_true", help="also ask JUDGE_* whether it shows")
    again.add_argument("--status", help="only reports with this status, e.g. dismissed")
    export = sub.add_parser("export", help="write a run's findings to a JSON file (read-only)")
    export.add_argument("run_id", help="the run's id (a unique prefix is enough)")
    export.add_argument("--out", type=Path, required=True, help="the JSON file to write")
    export.add_argument(
        "--data-dir", type=Path, help="where the run's screenshots are (default: DATA_DIR)"
    )
    local = sub.add_parser("run-local", help="one interactive run of an app on localhost")
    local.add_argument("url", help="http://localhost:PORT/... or http://127.0.0.1:PORT/...")
    local.add_argument("--viewport", help="the screen to start on, WIDTHxHEIGHT (default desktop)")
    local.add_argument(
        "--data-dir", type=Path, help="where to store the run's screenshots (default: DATA_DIR)"
    )
    local.add_argument("--export", type=Path, help="also write the run's findings to a JSON file")
    local.add_argument(
        "--engine", choices=["loop", "deep"], default="loop", help="the agent (default: loop)"
    )
    local.add_argument("--model", help="deep mode's model, a pinned ID (default: DEEP_MODEL)")
    resume = sub.add_parser("resume", help="queue a paused deep run again and process it")
    resume.add_argument("run_id", help="the run's id (a unique prefix is enough)")
    resume.add_argument("--export", type=Path, help="also write the run's findings to a JSON file")
    resume.add_argument(
        "--data-dir", type=Path, help="where to store the run's screenshots (default: DATA_DIR)"
    )
    sub.add_parser(
        "backfill-fingerprints", help="give findings stored before run 4 their fingerprint (J4)"
    )
    admin = sub.add_parser("make-admin", help="let a user see usage across workspaces (K4)")
    admin.add_argument("email")
    plan = sub.add_parser("set-plan", help="put a workspace on a plan: free, team, business (K4)")
    plan.add_argument("workspace_slug")
    plan.add_argument("plan_id")
    args = parser.parse_args(argv)

    settings = get_settings()
    setup_logging((settings.anthropic_api_key.get_secret_value(),))

    if args.command == "scan":
        out = args.out or REPO_ROOT / "reports" / datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        report = passive_scan(args.url, settings, LocalStorage(out), key_prefix="screenshots")
        write_report(report, out / "report.json")
        log.info("%d pages, %d bugs → %s", len(report.pages), len(report.bugs), out / "report.json")
        for bug in report.bugs:
            log.info("  [%s] %s", bug.severity, bug.title)
        return

    if args.command == "reverify":
        reverify(settings, args.run_id, args.judge, args.status)
        return

    if args.command == "score-runs":
        if not settings.judge_provider or not settings.judge_model:
            raise SystemExit("score-runs: pin the judge (JUDGE_PROVIDER and JUDGE_MODEL)")
        judge = make_judge(settings, make_client(settings))
        check_pinned_models([judge])
        score_finished_runs(
            make_session_factory(make_engine(settings, admin=True)),
            judge,
            [i for i in args.buggy.split(",") if i],
            [i for i in args.clean.split(",") if i],
            holdout=args.holdout,
            out=args.out,
        )
        return

    if args.command == "rescore-all":
        rescore_all(
            settings, args.out, args.extra, realworld_only=args.realworld_only, resume=args.resume
        )
        return

    if args.command == "export":
        from worker.export import find_run_id, write_export

        data_dir = args.data_dir or settings.data_path()
        with make_session_factory(make_engine(settings, admin=True))() as session:  # operator's
            run_id = find_run_id(session, args.run_id)
            out = write_export(session, run_id, args.out, data_dir=data_dir.resolve())
        log.info("run %s → %s", run_id, out)
        return

    if args.command == "run-local":
        from worker.local_run import local_settings, run_local

        local = local_settings(settings, args.url, args.data_dir or settings.data_path())
        llm = make_client(local)
        log.info("local run: provider=%s model=%s", llm.provider, llm.agent_model)
        # Creates its own workspace and reads the run back: an operator's command, like bench.
        sessions = make_session_factory(make_engine(local, admin=True))
        result = run_local(
            sessions,
            local,
            llm,
            args.url,
            args.viewport,
            export=args.export,
            engine=args.engine,
            model=args.model,
        )
        print(json.dumps(result, indent=2))
        raise SystemExit(0 if result["status"] == "done" else 1)

    if args.command == "resume":
        from worker.export import find_run_id
        from worker.local_run import resume_local

        sessions = make_session_factory(make_engine(settings, admin=True))  # an operator's
        with sessions() as session:
            run_id = find_run_id(session, args.run_id)
        if args.data_dir:
            settings = settings.model_copy(update={"data_dir": str(args.data_dir.resolve())})
        result = resume_local(sessions, settings, make_client(settings), run_id, args.export)
        print(json.dumps(result, indent=2))
        raise SystemExit(0 if result["status"] == "done" else 1)

    if args.command in ("make-admin", "set-plan"):
        # Operator commands: the admin connection, never the web app.
        with make_session_factory(make_engine(settings, admin=True))() as session:
            if args.command == "make-admin":
                ok = make_platform_admin(session, args.email)
                log.info("%s is a platform admin" if ok else "no user %s", args.email)
            else:
                ok = set_plan(session, args.workspace_slug, args.plan_id)
                log.info(
                    "%s → %s" if ok else "no workspace %s or plan %s",
                    args.workspace_slug,
                    args.plan_id,
                )
        raise SystemExit(0 if ok else 1)

    if args.command == "backfill-fingerprints":
        # Maintenance across every workspace: the admin connection, run by an operator.
        with make_session_factory(make_engine(settings, admin=True))() as session:
            log.info("fingerprinted %d older finding(s)", backfill_fingerprints(session))
        return

    settings = settings_for(settings, args)
    llm = make_client(settings)
    # The benchmark queues and scores runs in its own workspace and reads them all back: an
    # operator's command on the admin connection. The worker loop uses its own role.
    sessions = make_session_factory(make_engine(settings, admin=args.command == "bench"))
    reviewer = make_reviewer(settings)
    execute = make_execute(settings, make_storage(settings), reviewer=reviewer)
    with sessions() as session:
        # A run can't legitimately take longer than its time budget plus a grace period.
        recovered = recover_stale_runs(session, settings.max_run_seconds + STALE_GRACE_S)
    if recovered:
        log.warning("marked %d stale run(s) as failed", recovered)
    log.info("ready. provider=%s model=%s", llm.provider, llm.agent_model)
    if reviewer is not None:
        log.info("reviewer tier: provider=%s model=%s", reviewer.provider, reviewer.agent_model)

    def client_for(session, run, default):
        if default.provider == "fake" and run.model_config_id is None:
            # The scripted model of the e2e tests: every run starts its script from the top,
            # instead of the next run getting what the previous one left (run 5, K5).
            return make_client(settings)
        return client_for_run(session, run, default, settings)

    if args.command == "bench":
        judge = make_judge(settings, llm)
        log.info("benchmark judge: %s", judge_name(judge))
        if judge is llm and llm.provider == "ollama":
            log.warning(
                "the judge is the model under test; set JUDGE_MODEL to compare models fairly"
            )
    if args.command == "bench" and args.rescore:
        rescore_latest(sessions, judge)
        return
    if args.command == "bench":
        run_benchmark(
            settings,
            llm,
            judge,
            sessions,
            execute,
            args.runs,
            args.mode,
            args.holdout_runs,
            holdout_first=args.holdout_first,
            reviewer=reviewer,
            specs_file=HOLDOUT_SPECS if args.specs else None,
            flows=args.flows,
            engine=args.engine,
        )
        return
    if args.once:
        if not process_next(sessions, llm, execute, client_for, skip_benchmark=True):
            log.info("queue is empty")
        return
    last_recovery = last_retention = 0.0
    storage = make_storage(settings)
    while True:
        if time.monotonic() - last_retention > RETENTION_EVERY_S:
            with sessions() as session:
                purged = apply_retention(session, storage)
            if purged["runs"]:
                log.info("retention: purged %d run(s), %d file(s)", purged["runs"], purged["files"])
            last_retention = time.monotonic()
        if time.monotonic() - last_recovery > LEASE_S / 2:  # any live worker cleans up
            with sessions() as session:
                if recovered := recover_expired_leases(session, LEASE_S):
                    log.warning("failed %d run(s) whose worker stopped responding", recovered)
            last_recovery = time.monotonic()
        # A "Test sign-in" is quick and someone is waiting for it: before the next run.
        checked = process_login_check(sessions, settings)
        deliver_due(sessions, settings)  # webhooks whose time has come
        busy = process_next(sessions, llm, execute, client_for, skip_benchmark=True)
        if not busy and not checked:
            time.sleep(POLL_INTERVAL_S)


def settings_for(settings: Settings, args) -> Settings:
    """The settings this command runs with: `bench --specs` turns specs on for its own runs."""
    if getattr(args, "command", None) == "bench" and getattr(args, "specs", False):
        return settings.model_copy(update={"use_specs": True})
    return settings


def reverify(
    settings: Settings, run_prefix: str, use_judge: bool, only_status: str | None = None
) -> None:
    from sqlalchemy import String, cast

    from worker.reverify import reverify_run

    sessions = make_session_factory(make_engine(settings, admin=True))  # an operator's tool
    judge = make_judge(settings, make_client(settings)) if use_judge else None
    with sessions() as session:
        [run_id] = session.query(Run.id).filter(cast(Run.id, String).like(f"{run_prefix}%")).all()
        outcomes = reverify_run(
            session, uuid.UUID(str(run_id[0])), settings, judge=judge, only_status=only_status
        )
    print(json.dumps(outcomes, indent=2))


def run_benchmark(
    settings: Settings,
    llm: LLMClient,
    judge: LLMClient,
    sessions: sessionmaker[Session],
    execute: ExecuteFn,
    runs: int,
    mode: str,
    holdout_runs: int = 0,
    holdout_first: bool = False,
    reviewer: LLMClient | None = None,
    specs_file: Path | None = None,
    flows: bool = False,
    engine: str = "loop",
) -> None:
    """Queue the benchmark runs, process them with `llm`, then score them with `judge`.

    `engine="deep"` (run 9): the runs use deep mode; `llm` then only judges replays and
    duplicates, as in any run, and deep mode's own model comes from DEEP_MODEL.

    `holdout_first` queues the holdout app's runs before the shop's: a change is judged on the
    holdout first, and the shop runs can be stopped if it drops.

    The commit is read before the runs start: the runs use the code loaded now, and new
    commits made while a long benchmark runs must not relabel it.

    Run 6: a claude-cli model must be a full ID (refused before anything is queued), and the
    benchmark stops at once on a claude-cli usage limit or when its runs' API-equivalent cost
    reaches BENCH_MAX_COST_USD: runs not started are stopped, and the finished ones are scored
    and saved marked incomplete (off the leaderboard).
    """
    check_pinned_models([llm, reviewer])
    commit = git_commit()
    with sessions() as session:
        workspace = benchmark_workspace(session)
        ensure_demo_sign_in(session, workspace, settings)
        with_specs = ensure_bench_specs(session, workspace, settings, specs_file)
        with_flows = ensure_bench_flows(session, workspace, settings, flows)
        run_ids: dict[str, list[str]] = {}

        def queue_shop() -> None:
            run_ids["buggy"] = queue_runs(
                session, workspace.id, [settings.demo_url] * runs, mode, engine
            )
            run_ids["clean"] = queue_runs(
                session, workspace.id, [settings.clean_demo_url], mode, engine
            )

        def queue_holdout() -> None:
            if holdout_runs > 0:
                run_ids["holdout_buggy"] = queue_runs(
                    session, workspace.id, [settings.demo2_url] * holdout_runs, mode, engine
                )
                run_ids["holdout_clean"] = queue_runs(
                    session, workspace.id, [settings.clean_demo2_url], mode, engine
                )

        for queue in (queue_holdout, queue_shop) if holdout_first else (queue_shop, queue_holdout):
            queue()
    every_run = [run_id for ids in run_ids.values() for run_id in ids]
    log.info("benchmark: %d runs queued (%s)", len(every_run), mode)
    reason = process_until_done(
        sessions,
        every_run,
        lambda: process_next(sessions, llm, execute, only=every_run),
        settings.bench_max_cost_usd,
    )
    settings_note = {"specs": with_specs, "flows": with_flows}
    if reason is None:
        score_runs(sessions, judge, run_ids, commit, extra=settings_note)
        return
    log.error("benchmark stopped: %s", reason)
    with sessions() as session:
        done = {
            str(r.id)
            for r in session.query(Run).filter(Run.id.in_(every_run))
            if r.status == "done"
        }
    finished = {kind: [i for i in ids if i in done] for kind, ids in run_ids.items()}
    extra = {
        **settings_note,
        "invalid": reason,
        "incomplete": {"finished": len(done), "planned": len(every_run), "runs_planned": run_ids},
    }
    score_runs(sessions, judge, finished, commit, extra=extra)


def process_until_done(sessions, run_ids: list[str], process, cap_usd: float) -> str | None:
    """Process the benchmark's runs one at a time until all are final; returns None, or why it
    stopped early (stop_reason), after stopping the runs that hadn't started."""
    while True:
        with sessions() as session:
            runs = [session.get(Run, run_id) for run_id in run_ids]
            if all(run.status in FINAL for run in runs):
                return None
            if reason := stop_reason(session, run_ids, cap_usd):
                stop_queued(session, run_ids, reason)
                return reason
        if not process():
            time.sleep(1)


# The demo shop's own test account, shown on its login page (apps/demo/src/store.tsx): not a secret.
DEMO_ACCOUNT = ("demo@example.com", "password123")


def ensure_demo_sign_in(session: Session, workspace, settings: Settings) -> None:
    """Run 4 (owner's question 3, decided without owner, option a): the shop benchmark runs signed
    in with a saved sign-in setup, as a customer's app behind a login would; logout is then denied,
    so planted bug 11 can't be triggered (reported separately). The holdout app has no login."""
    from urllib.parse import urlsplit

    from worker.db.models import LoginSetup
    from worker.secret_box import encrypt_secret, server_key

    raw_key = settings.model_keys_secret.get_secret_value()
    if not raw_key:
        log.warning("MODEL_KEYS_SECRET isn't set: the shop benchmark runs without a saved sign-in")
        return
    key = server_key(raw_key)
    for url in (settings.demo_url, settings.clean_demo_url):
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        exists = (
            session.query(LoginSetup).filter_by(workspace_id=workspace.id, origin=origin).first()
        )
        if exists:
            continue
        username, password = DEMO_ACCOUNT
        session.add(
            LoginSetup(
                workspace_id=workspace.id,
                origin=origin,
                kind="form",
                login_url=f"{origin}/login",
                username=username,
                password_ciphertext=encrypt_secret(password, str(workspace.id), key),
            )
        )
    session.commit()


# The owner's holdout specs (run 7, M3): written from the app's intended behaviour, never from its
# bug list (tests/test_spec_guard.py checks).
HOLDOUT_SPECS = REPO_ROOT / "apps" / "demo2" / "specs.md"
BENCH_SPEC_TITLE = "Holdout specs (owner)"


def ensure_bench_specs(
    session: Session, workspace, settings: Settings, specs_file: Path | None
) -> bool:
    """With `specs_file`: the holdout's two builds are targets with that one spec (replaced if it
    changed). Without: their specs are removed, so the holdout runs have none. Returns whether
    the runs have specs. The shop never gets specs here."""
    from worker.db.models import Spec, Target
    from worker.spec_store import origin_of

    body = specs_file.read_text(encoding="utf-8") if specs_file else None  # raises if missing
    for url in (settings.demo2_url, settings.clean_demo2_url):
        origin = origin_of(url)
        target = (
            session.query(Target).filter_by(workspace_id=workspace.id, origin=origin).one_or_none()
        )
        if target is None:
            if body is None:
                continue
            target = Target(workspace_id=workspace.id, origin=origin, name="Holdout")
            session.add(target)
            session.flush()
        specs = session.query(Spec).filter_by(target_id=target.id).all()
        if body is None:
            for spec in specs:
                session.delete(spec)
            continue
        if len(specs) == 1 and specs[0].body == body:
            continue
        for spec in specs:
            session.delete(spec)
        session.flush()
        session.add(
            Spec(workspace_id=workspace.id, target_id=target.id, title=BENCH_SPEC_TITLE, body=body)
        )
    session.commit()
    return body is not None


def ensure_bench_flows(session: Session, workspace, settings: Settings, enabled: bool) -> bool:
    """With `enabled`: the shop (DEMO_URL) is a target with the three demo journeys (kept with their
    saved scripts between benchmarks, as a team's would be). Without: the shop has no flows."""
    from worker.db.models import Flow, Target
    from worker.flows import DEMO_SHOP_FLOWS
    from worker.spec_store import origin_of

    origin = origin_of(settings.demo_url)
    target = session.query(Target).filter_by(workspace_id=workspace.id, origin=origin).one_or_none()
    if not enabled:
        if target is not None:
            session.query(Flow).filter_by(target_id=target.id).delete()
            session.commit()
        return False
    if target is None:
        target = Target(workspace_id=workspace.id, origin=origin, name="Shop")
        session.add(target)
        session.flush()
    have = {f.name for f in session.query(Flow).filter_by(target_id=target.id)}
    for position, (name, goal) in enumerate(DEMO_SHOP_FLOWS):
        if name not in have:
            session.add(
                Flow(
                    workspace_id=workspace.id,
                    target_id=target.id,
                    name=name,
                    goal=goal,
                    position=position,
                )
            )
    session.commit()
    return True


def rescore_latest(sessions: sessionmaker[Session], judge: LLMClient) -> None:
    """Re-match the reports of the latest benchmark's runs (after a matching fix), save anew.

    The new row keeps the commit the runs were made on; the commit the rescore ran on is
    recorded separately, so a rescore never looks like a fresh benchmark of newer code.
    """
    with sessions() as session:
        latest = session.query(BenchmarkResult).order_by(BenchmarkResult.created_at.desc()).first()
        if latest is None:
            log.error("no benchmark result to rescore; run `uv run worker bench` first")
            return
        runs, original_commit = latest.details["runs"], latest.git_commit
    log.info("rescoring the runs of commit %s", original_commit)
    score_runs(sessions, judge, runs, original_commit, rescore_commit=git_commit())


def score_runs(
    sessions: sessionmaker[Session],
    judge: LLMClient,
    run_ids: dict[str, list[str]],
    commit: str,
    rescore_commit: str | None = None,
    extra: dict | None = None,
) -> None:
    """Match every reported bug to its app's bugs.json, compute the scores, print and save."""
    with sessions() as session:
        scores = score_set(
            session,
            judge,
            run_ids.get("buggy", []),
            run_ids.get("clean", []),
            load_planted(),
            commit,
            load_intended(),
        )
        if run_ids.get("holdout_buggy"):
            scores.holdout = score_set(
                session,
                judge,
                run_ids["holdout_buggy"],
                run_ids.get("holdout_clean", []),
                load_planted(HOLDOUT_BUGS_JSON),
                commit,
                load_intended(HOLDOUT_BUGS_JSON),
            )
        scores.rescore_commit = rescore_commit
        every = [i for ids in run_ids.values() for i in ids]
        scores.reported_models = reported_models(session, every)
        save_scores(session, scores, run_ids, extra)
    print_scores(scores)


if __name__ == "__main__":
    main()


def rescore_all(
    settings: Settings,
    out: Path,
    extra: list[str],
    realworld_only: bool = False,
    resume: bool = False,
) -> None:
    """Run 10: re-match every saved result and real-world row with today's matcher and write
    before, after and every changed decision to `out`. Read-only: nothing is saved in the
    database. The judge must be pinned (JUDGE_PROVIDER / JUDGE_MODEL), as for the benchmark."""
    from worker.db.models import BenchmarkResult
    from worker.rescore import (
        realworld_bugs,
        realworld_rows,
        rescore_realworld_row,
        rescore_result,
        rescore_runs,
    )

    if not settings.judge_provider or not settings.judge_model:
        raise SystemExit("rescore-all: pin the judge (JUDGE_PROVIDER and JUDGE_MODEL)")
    judge = make_judge(settings, make_client(settings))
    check_pinned_models([judge])
    sessions = make_session_factory(make_engine(settings, admin=True))
    report: dict = {"judge": judge_name(judge), "rescore_commit": git_commit(), "results": []}
    if resume and out.exists():  # a run cut short (the database went away): keep what it did
        earlier = json.loads(out.read_text(encoding="utf-8"))
        report["results"] = earlier.get("results", [])
        report["realworld"] = earlier.get("realworld", [])
    done = {r["result"] for r in report["results"]}
    done_rows = {(r["bug"], r["runs"][0]["run"]) for r in report.get("realworld", []) if r["runs"]}

    def save() -> None:
        out.write_text(json.dumps(report, indent=1, default=str) + "\n", encoding="utf-8")

    with sessions() as session:
        results = session.query(BenchmarkResult).order_by(BenchmarkResult.created_at).all()
        if realworld_only:
            results, extra = [], []
        for result in results:
            if result.details.get("invalid") or result.rescore_commit or str(result.id) in done:
                continue  # never on the leaderboard; a rescore of another row; or done already
            log.info("rescoring %s (%s, %s)", str(result.id)[:8], result.model, result.git_commit)
            report["results"].append(rescore_result(session, judge, result))
            save()
        report["extra"] = []
        for spec in extra:
            label, commit, buggy, clean = spec.split(":")
            log.info("rescoring %s", label)
            scores = rescore_runs(session, judge, buggy.split(","), clean.split(","), commit)
            report["extra"].append({"label": label, "commit": commit, "after": scores})
            save()
        bugs = realworld_bugs()
        report["realworld"] = report.get("realworld", [])
        for row in realworld_rows():
            if row["runs"] and (row["bug"], row["runs"][0]["run"]) in done_rows:
                continue
            log.info("rescoring real-world %s (%s)", row["bug"], row["date"][:10])
            report["realworld"].append(rescore_realworld_row(session, judge, row, bugs))
            save()
    log.info("written to %s", out)


def score_finished_runs(
    sessions: sessionmaker[Session],
    judge: LLMClient,
    buggy: list[str],
    clean: list[str],
    holdout: bool = False,
    out: Path | None = None,
) -> BenchmarkScores:
    """Score runs made outside `bench` (run 10: deep mode on the holdout, through run-local)
    against the shop's or the holdout's bugs.json. Prints the scores; saves nothing in the
    database (a result row would put a shop-less result on the leaderboard)."""
    from dataclasses import asdict

    from worker.export import find_run_id

    with sessions() as session:
        buggy_ids = [find_run_id(session, i) for i in buggy]
        clean_ids = [find_run_id(session, i) for i in clean]
        path = HOLDOUT_BUGS_JSON if holdout else BUGS_JSON
        planted, intended = load_planted(path), load_intended(path)
        scores = score_set(session, judge, buggy_ids, clean_ids, planted, git_commit(), intended)
    print_scores(scores)
    if out:
        out.write_text(json.dumps(asdict(scores), indent=1, default=str) + "\n", encoding="utf-8")
    return scores
