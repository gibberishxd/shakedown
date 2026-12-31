# Dev log

Two or three lines per session: what I did, what broke, what I decided and why.
Benchmark scores go here too, once Phase 2 exists.

## 2026-11-05
- Scaffolded the monorepo: Next.js web app, Vite demo shop, Python worker, Postgres via Docker, CI for both languages.
- Decided: Python for the worker (AI tooling lives there), TypeScript for the web app; a Postgres `runs` table instead of a separate queue.
- Finished Phase 0 setup on Windows: Node 26 (scoop), Python 3.12 (uv), Docker Desktop on D: (C: was nearly full), gh. Moved `ci.yml` into `.github/workflows/`, pushed to GitHub, CI green.
- Broke: Docker's installer needs ~3.9 GB free on C: even when installing to D:; and `git push` was refused until `gh` got the `workflow` scope.

## 2026-11-09 (overnight, demo v1)
- Mac setup: Node 24 via fnm (arm64), Postgres on 5433 (a system Postgres owns 5432), worker
  venv rebuilt on arm64 Python (Intel `uv` had built an x86 venv that broke background runs).
- Built M1–M9: demo shop with 12 planted bugs + clean build; Prisma schema and Postgres queue;
  deterministic checks + passive scan; agent loop with deny list, budgets, loop detection and
  injection fencing; replay + dedup; Next.js app (live run page, reports, history); benchmark
  script + page; sign-in, workspaces, domain verification, quota, audit log, share links; README.
- Broke and fixed: the SSRF guard first used Playwright's request interception, which doesn't
  see redirect hops (a test caught a redirect to 10.0.0.5 getting through) → rewritten as an
  egress proxy that checks every hop and connects to the vetted IP. The benchmark first said
  0% because the matcher rejected `"match": "2"` (a string) → fixed, rescored.
- Benchmark (local qwen3-vl:8b, no API key): recall 33%, precision 100%, 0 false alarms, $0.
  All recall came from deterministic checks; the 8B model explores but rarely reports. Next:
  the same benchmark with Claude.

## 2026-11-10
- Benchmarked a bigger local model, gemma4:12b (Ollama, ~8 GB, fits in 16 GB): recall 42% vs
  33% for qwen3-vl:8b, 0 false alarms on the clean shop, $0, 522 s/run.
- First bug found by the model itself: bug 9 (Wool Socks "$NaN") in 3/3 runs.
- Precision showed 90% only because the matcher filters by page: the cart NaN (bug 9's symptom
  on `/cart`) counted as unmatched. Next: decide how matching handles cross-page symptoms.

## 2026-11-10 (run 2, stopped early at the usage limit)
- Gemma 4 12B with a 1200 s limit used all 40 steps and still found only bug 9: recall 42%,
  precision 100%, 0 false alarms, 1101 s/run. The time limit wasn't the bottleneck; the model is.
- Fixed from the review, test first: off-site clicks, loop detection that punished real
  testing, a pinned benchmark judge, DEV_MODE off by default, a rule-table deny list, an
  unspoofable visitor rate limit with an atomic quota, share-link screenshots, a pinned
  domain-verification fetch.
- Next: G2.1–G2.4 (viewport/double-click/reload/note tools, richer observation, QA charter,
  robust replay), then G3–G8 of docs/RUN_PLAN_2.md.

## 2026-11-10 (run 2, unattended, branch agent-v2)
- Built G1–G7 of docs/RUN_PLAN_2.md, test first: safety fixes (dev mode off by default, rule-table
  deny list, unspoofable rate limit, atomic quota, share-link screenshots, pinned verification
  fetch), tester's tools (double-click, reload, phone viewport, notes), field-aware observation,
  a generic QA charter, exact-element replay, AI-only recall, a holdout app, a live browser pane,
  "bring any model" (OpenAI-compatible client, encrypted workspace keys, Test connection,
  leaderboard), a local claude-cli provider, ESLint, and an e2e CI job. CI green.
- Measured: Gemma 4 12B 0% AI-only on shop and holdout (it noted a bug instead of reporting it;
  replay lost a correct report). One Sonnet run via claude-cli: AI-only 13%, but it reported two
  more planted bugs that replay dismissed. Verification is now the bottleneck, not the model.
- Broke and fixed: claude-cli started inside the repo could read bugs.json (now runs restricted in
  a temp folder); number inputs were recorded as "textbox" instead of "spinbutton".

## 2026-11-11 (run 3, unattended, branch agent-v3)
- H0–H8 of docs/RUN_PLAN_3.md, test first: replay waits for SPA routes and starts each bug in a
  fresh browser context (Sonnet's lost reports for bugs 5 and 8 now verify), a verification
  funnel with "correct but discarded", the sign-in flake fixed at its cause (Auth.js CSRF race),
  run leases and a queue concurrency test, an EXPLAIN-backed index, docs/DATABASE.md, Node 24 CI.
- Measured: Gemma 12B with a charter reminder now uses every technique and reaches 7/12 bug
  states but reports ~1 (shop AI-only 8%, holdout 0%). One Sonnet benchmark via claude-cli:
  shop AI-only 38% (was 13%), recall 58%, holdout 25% / 50%; its 3 "false alarms" are real
  bugs in the clean build. Next limit for small models: recognising a wrong state.

## 2026-11-11 (run 4, branch agent-v4)
- Pipeline-ready: sign-in setups for apps behind a login (encrypted, scrubbed, logout denied),
  /api/v1 with hashed keys, JUnit and signed webhooks plus a CI script, fingerprints with
  new/still/fixed and triage, roles, invitations, audit log, Postgres row-level security, Docker
  images and a production stack (Postgres, SeaweedFS, N workers) run locally end to end.
- Measured: the expected-vs-actual check flags contradictions but Gemma 12B dismisses most
  (holdout 0% → 0%, kept); final Gemma benchmark shop AI-only 0% (bug 8 found twice, dismissed by
  the replay judge). Sonnet not run without the owner's yes.
- Learned the hard way: no e2e tests during a benchmark (D67), stop processes by PID only (D71),
  and keep the dev and production compose files apart (D77).

## 2026-11-12 (run 5, branch agent-v5)
- Trustworthy: replay measures what the last action changed (text, fields, storage, requests,
  dialogs, toasts, browser validation) instead of judging one screenshot; all 7 rejected "Save
  does nothing" reports verify. A reviewer tier (any provider, text-only too) judges flagged steps;
  lists the crawl finds remind the agent to open an item. Postgres enforces its own rules:
  non-superuser roles, every query under RLS, audit/triage/updated_at triggers, claim/quota/
  retention functions, plans and usage events. New teams get a Getting started path (e2e).
- Measured on a 16 GB Mac: Gemma alone shop AI-only 7%, with a local qwen3:14b reviewer 19% (bug
  13 found for the first time), holdout 0% either way, so the reviewer stays optional.
- Learned: the browser's own form validation looks like "nothing happened" to a DOM diff; a
  dev-only fake model shared between runs breaks the second e2e test; test as the real roles.

## 2026-11-15 (run 6, branch agent-v6)
- Measurable Claude: claude-cli runs pinned model IDs, record the model the CLI reports and all
  four token types, and store an API-equivalent cost estimate per step and run that the budgets
  spend; a usage limit or a credit-paid call stops everything, once.
- Measured: Haiku 5.5 agent shop 26% / holdout 62% at ~$0.07 a run; Sonnet 5.5 agent 33% / 75%
  at ~$1.5 a run; Gemma + a Sonnet or Opus reviewer 0% on the holdout. Default recommendation:
  Haiku as the agent (D91).
- Learned: a strong reviewer can't see what a weak explorer doesn't flag; the CLI writes 1-hour
  cache entries (2× input price); a strong reviewer finally reached a code path no test covered.

## 2026-11-16 (run 7, branch agent-v7)
- Haiku 5.5 is the default agent; the "my tools are unavailable" finish gets one correction;
  four unplanted demo behaviours fixed in both builds as benchmark v2 (and my own double-click
  guard broke replays until it was keyed on the click's detail).
- Built: specs per target (pgvector in Postgres, nomic-embed-text locally, per-page retrieval for
  the agent and the judge; off by default until the owner's holdout specs are measured), critical
  flows (learned once, replayed with no model: 36 calls to learn three shop journeys, 0 to check
  them next run), and an MCP server for Claude Code and Cursor.
- Measured on v2: Haiku shop 30–33%, holdout 62–75%; Sonnet shop 48%, holdout 50% at ~16× the
  cost. Learned: measure a feature inside the real benchmark setup too (a signed-in run hid the
  credentials a sign-in journey needed), and a saved failure needs a way to be rechecked.

## 2026-11-17 (run 8, branch agent-v8)
- Key safety first: claude-cli no longer inherits the API key (test first). The first real Claude
  API calls cost $0.111 in total (about $0.016 per benchmark run, matching the token counts).
- Failing journeys go back to the agent every 3rd run; every recall now has a 95% interval. With
  8 runs per app, Haiku is shop 40% (30–52%), holdout 62% (45–77%), and most earlier "differences"
  were noise.
- Real-world benchmark (IT-Tools, react-admin): 0 of 18 real reported bugs found (0–18%). In 6
  runs the agent got to the bug and didn't report it: the main open problem.

## 2026-11-26 (run 9, deep mode, evaluation)
- Deep mode re-measured on the demo shop: recall 85%, AI-only 78% (bug 9 now survives
  verification), precision 62%, 6 false alarms on the clean build, all of them real shop
  behaviour on a hand check (`docs/DEEP_REVIEW_RUN9.md`). Real-world: recognised IT-1 and IT-5,
  2 of 2, where the loop never reported a real bug.
- Built: console errors, uncaught exceptions and failed requests seen during a deep run become
  deterministic findings (D121); the first run with it showed a broken link reported twice, fixed
  test-first the same day.
- Learned: the benchmark's "false alarms" were mostly the clean shop's own unplanted bugs; a run
  paused on the usage limit needs re-scoring after its verification; `DEEP_AUTH` defaults to the
  API path, so the login has to be chosen explicitly.


## 2026-12-06 (run 10, the owner away; stacked PRs #37–#47)
- Decided by the owner (D122) and built: matcher rules a–c plus "bug 3's 404 page is bug 3"; a
  re-score of every saved result (21 of 27 unchanged, 6 up; real world, hand-checked, the loop
  goes from 0 to 3/18, 1/12, 1/1, all IT-1); benchmark v3 (the shop's real unplanted bugs fixed in
  both builds); tap targets at WCAG AA; open questions 7–9 (7 was never a bug).
- Measured on the owner's login ($0): shop v3 deep mode 85% / AI-only 78% / precision 82% / 3.0
  clean reports (all deliberate), the loop 58% / 39% / 100% / 2.0; holdout deep 100% / 100% (4/4);
  real world, deep mode recognised 5 of 6 (RA-1 weakly, RA-2 never reached). Passive API checks
  for every engine: no new false alarm on either clean build, the holdout's 503 now one finding.
- Learned: the judge's rule b is generous (2 loose matches in the re-score, both caught by hand);
  a test that reads `git show` passes locally and fails in CI's shallow clone; one warning per page
  can mean one problem 49 times; a protocol-relative URL fails over plain-http localhost.

## 2026-12-06 (after run 10, the owner's "do everything"; PRs #48–#51)
- Merged run 10 (#37–#47). Rule b tightened ("the same kind of problem elsewhere is not the same
  cause; name the fix") and every result re-scored: the real-world loose match is gone, the
  holdout's guest-name one isn't, so rule-b matches stay hand-checked.
- Console warnings are one finding per problem, not per page (IT-4: 49 → 1). Benchmark v4: the
  shop's N1 and L1 and the holdout's H1–H6 fixed in both builds; both clean builds crawl with 0
  findings. README results brought up to date (deep mode first, with its wide intervals).
- Learned: a tightened prompt fixes the case it was written for, not every case like it; a
  README that stops at an old run undersells the product more than any bad number.
- Merged #48–#52 into main in order, each with CI green; nothing open.
- Learned: git here has no GitHub login, so pushes go through the `gh` CLI's login;
  `gh auth setup-git` would make plain `git push` work.

## 2026-12-09 (benchmark v4, the owner's login)
- Measured both engines on v4, $0 charged (~$4.2 API-equivalent, no usage limit): deep mode shop
  69% / AI-only 56% / precision 92%, holdout 100% (4/4); the loop shop 54% / 33% / 95%, holdout
  83% / 75% / 100%. Clean false alarms 1.0 / 0.0 for both engines (v3: deep 3.0 / 6.0).
- Hand check: all four rule-b matches right; every unmatched report is B4, B6 or the injection
  review.
- Learned: deep mode found bug 8 and verification lost it, because its fallback replays end where
  the report was filed (190 steps later), not at the report's last step; and an agent that tests
  two invalid fields at once can talk itself out of a bug (bug 6).

## 2026-12-10 (after benchmark v4: verification fixes, PRs #56–#61)
- Fixed what verification lost: replay compares the action under test, not a closing reload
  (D132); deep reports re-checked from their own steps, every plan's verdict kept; measurements
  fall back like replay and replay waits for the right element (D134); deliberate demo behaviour
  listed apart (D133); "does nothing" read from the title (D135, #61).
- Measured on the owner's login ($0): deep mode on the shop 78% AI-only / 85% / 100% precision in
  two runs (v4 before: 56% / 69% / 92%); the loop unchanged on the shop, its holdout 50% / 67%
  (one bug lost to the classifier, now fixed; the rest within noise).
- Learned: `run-local` isn't signed in like `bench`, so it can't stand in for a benchmark run;
  a single-page app changes the URL before it draws the page; the judge can be talked into a
  report's story when the replay says otherwise.

## 2026-12-12 (missed bug classes: A1 and A2, PRs #65 and #66)
- A real-world comparison on a private target showed which bug classes Shakedown misses; the work
  closes them one group at a time, each with a planted shop bug (benchmark v5) and a quiet clean
  build.
- A1 (D137): content that shifts sideways inside an overflow: hidden box, probed at three widths
  and after typing; planted bug 14 found at 375 px. A2 (D138): calls to action that die once the
  page is scrolled, a click matrix at the top, middle and bottom; planted bug 15 found at both
  widths. Deep mode's click now says what lies on top instead of clicking through.
- Learned: Playwright's click hides this bug class: it scrolls or retries until the element can
  be clicked. A visitor clicks where they see it.

## 2026-12-14 (A5: read-only mode, PR #67)
- A per-run "live site: never send data" option (D139): every browser of a read-only run refuses
  every method but GET/HEAD/OPTIONS, never connects a WebSocket and blocks service workers;
  signing in is the one send allowed. Refusals are listed per page, in the summary and on the
  run page.
- A blocked request is ours only if we aborted that exact method and URL; Chrome's
  "ERR_BLOCKED_BY_CLIENT.Inspector" had slipped past the old exact-match filter.
- Learned: in Playwright a page route runs before the context's, and `continue_()` skips the
  context's route where `fallback()` doesn't; a service worker's requests skip routes entirely.

## 2026-12-15 (A2 finished, D140–D142; #65–#67 merged)
- Every agent click on a link or button is watched for 2 s (D140); one that did nothing is
  re-clicked on a fresh load, and only one still dead is a finding. The matrix scrolls with the
  mouse wheel and retries after scrolling up, so hide-on-scroll headers are no false alarm.
- Bug 8 stays agent-detected (D141 reverted in D142): the click watch confirms it only after an
  agent clicks Save. The holdout's clean build passed the new click checks with zero findings.
- Learned: taking a bug out of a recall denominator rewards a run that missed it; a bug is
  "deterministic" only if the free checks reach it without any agent.

## 2026-12-30 (CI fixed on #73–#77; status text brought up to date)
- The localisation test failed only on Linux CI: the Georgian button text overflowed its box
  by 11 px with macOS fonts and not at all with Linux's narrower fallback. A longer, realistic
  translation overflows by 62 px; the detector was right, the fixture was too tight.
- #68–#77 merged into `main` in order, then the Dependabot bumps #54 and #55; benchmark v5 is next.
- Learned: a layout fixture needs a margin that survives a different font, not just this Mac's.

## 2026-12-30 (project review; the documentation checked against the code)
- Brought up to date: README, WALKTHROUGH's core sections (they still described demo v1), DATABASE
  (diagram regenerated: 25 tables, not 20), DEPLOY, ROADMAP, PROGRESS, the web pages' text.
- Found on the way, not fixed yet: a passive scan pressed a "Delete my account" button that covered
  a link (the dead-click check clicks a point, not an element), and the production compose file
  never passes the sign-in settings or the Claude API key.
- Learned: a safety rule has to sit where the click happens, not only where the agent asks for it;
  and a documented setting is only real once `docker compose config` shows it in the container.

## 2026-12-31 (the passive scan's click fixed, D152)
- The dead-click check pressed whatever covered a link. Now it moves the mouse there, looks, and
  presses only links; planted bug 15 is still found, without pressing what covers it.
- Writing the tests showed two more ways in: a button that appears only on hover, and one inside the
  link itself. Checking the same code turned up another bug: the recheck finds a control by its
  position and can press a different one (fixed the same day, D153; the matrix had it too).
- Learned: "find the point, then click it" is two steps, and the page can change in between; look
  last, right before the press.
- The run form takes an address without `https://` (`example.com`; `localhost:5173` gets `http://`),
  and every dropdown is one component now: the browser's own arrow sat against the edge.
- A quota test failed only because of the date: one month before 31 December is "31 November", which
  rolls over to 1 December.

## 2026-12-31 (the production file passes every setting, D154)
- `docker-compose.prod.yml` dropped 36 settings, so in production nobody could have signed in and the
  Claude key would have done nothing. It names all of them now; a test compares it with the code.
- Broke on the way: the README's first step, `cp .env.example .env`, gave a worker that didn't start
  (a blank price isn't a number). My own `.env` doesn't have those lines, so it never showed.
- Learned: a list kept by hand next to the code goes out of date without a sound; let a test compare
  the two.
