# Open questions

Questions that came up during work the owner asked to be done without stopping. Each one has the
choice that was made so work could continue; the owner can overrule any of them.

Format: the question, the choice made, and why. Newest last.

## Run 9 (deep mode)

1. **Do plans cap deep runs?** Plans have a per-run step limit for the current loop (`consume_quota`'s
   `max_steps`, e.g. 40 on free). Choice: it doesn't apply to deep runs; their limits are the
   workspace's (default 400 steps, 60 minutes), lowered only by the run's own. Why: quality first
   (D111), and the customer pays the model with their own key. A plan limit for deep runs is a
   pricing decision.
2. **The benchmark's cost cap with deep runs.** `BENCH_MAX_COST_USD` (default $5, API-equivalent)
   still stops a benchmark, and a deep run can pass it alone. Choice: unchanged; for deep
   evaluation runs set `BENCH_MAX_COST_USD=0` (no cap) or a value you choose, once you approve the
   cost. A paused run stops the benchmark either way.
3. **Console and network errors from deep runs as deterministic findings.** The loop turns errors
   it saw while clicking into findings; deep mode doesn't yet (its log isn't kept per page).
   Choice: not in run 9; the model has console and network tools and a checklist area for them,
   and the crawl's deterministic findings stay.
   **Done (2026-11-26, the owner's step 3, D121):** deep runs now turn them into deterministic
   findings, as the loop does.
4. **Keyboard-probe steps aren't replayed.** Their key presses leave a state replay can't rebuild,
   so later replay steps can diverge. Choice: probes are evidence only; a keyboard finding is
   verified by probing the same control again in a fresh browser.
5. **A resumed run's browser state.** A resumed run starts the browser fresh on the target (a cart
   or sign-in is gone; a saved login setup signs in again). Choice: the resume prompt tells the
   model to rebuild what it needs.
6. **Carrying fixes up the stacked branches: rebase or merge?** The owner asked for a rebase of
   the branches above a fix, but every `deep-*` branch is already pushed, so a rebase needs a
   force-push, which the same instructions stop on. Choice: merge the fixed branch into the one
   above it, in order (as the stack was updated before: "Merge branch 'deep-run' into
   deep-web"). The history is busier, nothing is rewritten. A rebase can still be done at merge
   time.
7. **Errors logged before a pause.** D121's per-page error log lives in the toolbox, so a run that
   pauses on a usage limit loses what it logged before the pause; only errors seen after the
   resume become findings. Choice: accepted for now (pauses are rare, and the crawl's findings and
   the model's own reports are kept). Saving the log with the coverage is a small change if
   wanted.
   **Checked (2026-12-05, run 10): the loss doesn't happen.** `run_deep` saves the toolbox's
   log as findings right after the agent stops, a pause included (`save_runtime_findings`, the
   same commit that wrote this question). Two tests now hold it: errors seen before a usage limit
   are findings at the pause and stay after the resume, and errors seen in both segments are
   reported once. No code change. What still loses the log is a worker that dies mid-run (a
   crash, a kill), and such a run fails instead of pausing, so it can't resume anyway.
8. **A clipboard error caused by our test browser.** On IT-Tools, a deep run that clicks a "copy"
   button gets "Uncaught exception: NotAllowedError: Failed to execute 'writeText' on 'Clipboard'",
   which D121 now reports as a deterministic finding. A real user's browser allows `writeText`
   after a click; ours has no clipboard permission, so this is the harness's error, not the
   site's. Choice: not changed in run 9 (the browser context is shared with the loop and the
   crawl). The likely fix is to grant `clipboard-read`/`clipboard-write` in the guarded context
   for every engine, measured on the benchmarks like any change. Until then, count it as a
   false alarm when it shows.
   **Done (2026-12-05, run 10, D123):** every context the worker opens grants `clipboard-read` and
   `clipboard-write`, test first. The headless browser's clipboard is its own, in memory: checked
   that a page can't read the Mac's clipboard and its writes don't reach it.
9. **Scoring a paused run: a candidate counts as "verified".** `benchmark.stage_of` treats every
   report that isn't dismissed, a duplicate or unverified as verified, including candidates whose
   verification hasn't run because the run paused. The real-world runner then prints "found" for
   a paused run (IT-5, 2026-11-26). Choice: not changed (matching and scoring are the owner's);
   a paused run is re-scored after it is resumed and verified, and its first, provisional row in
   `apps/realworld/results.jsonl` is marked as such in `docs/REAL_WORLD.md`. A one-line fix would
   be `if bug.status == "candidate": return "candidate", None`.
   **Done (2026-12-05, run 10, the owner's step 2):** a candidate of a *paused* run is stage
   "pending": not verified, not found, counted apart in the verification funnel (test first).
   A candidate of a finished run (the loop's reports left unchecked when its budget ran out) is
   still counted as reported, as before, so no saved loop result changes.


## Run 10 (2026-12-05, the owner away)

10. **Does decision 4 (tap targets at 24 px) change the layout check?** The check flags targets
    under 44 px on small screens (D105, WCAG AAA). Choice: yes, it flags under 24 px (WCAG 2.2 AA,
    2.5.8, with its spacing exception) as part of benchmark v3, test first. A best-practice note
    for 24–44 px isn't added: the owner said "at most", and a note nobody acts on is noise.
    **Done (run 10, D126):** its own PR, test first, before the evaluation runs.
11. **R1 (search with a trailing space finds nothing) in benchmark v3.** The owner's list of fixes
    names C1–C5, B3 and B8 but not R1, which the review also recommended as a real bug.
    Choice: fixed in both builds too, since decision 1 accepts every recommendation.
12. **Run 10's PRs are stacked.** Every PR updates `docs/PROGRESS.md` and this file, so
    independent branches from `main` would conflict with each other. Choice: each branch starts
    from the one before (as run 9 did); merge them in order.
13. **Saving the re-scored results.** `bench --rescore` saves a new database row per re-score;
    re-scoring every saved result that way would put a copy of each one on the leaderboard.
    Choice: `worker rescore-all` is read-only; it writes a JSON file (committed as
    `docs/rescore-run10.json`), and BENCHMARKS.md and REAL_WORLD.md show before and after side by
    side. New benchmark runs are scored with the new rules as usual.
14. **The real-world bugs' root cause for rule b.** The judge can only apply "one fix solves both"
    if it knows the cause. Choice: each real-world bug in `apps/realworld/bugs.json` got a one-
    sentence `cause` written from its upstream fix commit (read in the local clones). The demo
    shops' descriptions already state their causes, so they got none.
15. **The judge's rule b can be too loose.** In the re-score, gemma4:12b matched "a long guest name
    overflows the bookings list" to the holdout's bug 6 (a `nowrap` on the room title) as "same
    cause": the same kind of problem, a different element and a different fix. Choice: the table
    shows the judge's number and the hand-checked one side by side; the prompt isn't changed after
    seeing this (it would need another full re-score, and one case is thin evidence). Suggested
    for later: add "the same kind of problem on a different element is not the same cause" to
    rule b, and measure it with a re-score.
    **Done (D130):** rule b says so, the judge names the fix, and every result was re-scored.
    Result: the IT-5 case is fixed, the holdout's guest-name case isn't (the judge names a generic
    fix). Left as is: rule-b matches stay hand-checked. A next step, if wanted: a stronger judge
    for rule-b decisions only (the pinned judge stays for the rest, so results stay comparable).

16. **Console warnings are one finding per page.** In IT-4's deep run, the same missing-translation
    warnings came back as 49 findings, one per page visited (errors are already grouped across
    pages by their text, D14). Choice: not changed in run 10 (it's a findings change outside the
    steps); recommended: group console warnings across pages by their text like errors, so this
    is one finding listing 49 pages. Precision on the demo apps doesn't move (their pages have no
    warnings).
    **Done (D130):** warnings seen on the same pages are one finding, titled by the warnings.
