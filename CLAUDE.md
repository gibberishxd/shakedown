# Shakedown

**Source of truth: [`docs/PRODUCT_BRIEF.md`](docs/PRODUCT_BRIEF.md).** Read it first. Progress is in
`docs/PROGRESS.md`, decisions in `docs/DECISIONS.md`, a study guide per component in
`docs/WALKTHROUGH.md`. `docs/PLAN.md` is the earlier roadmap, superseded by the brief.

A B2B web product: a team pastes their web app's URL, an AI agent explores it like a manual QA
tester and reports bugs with evidence. It measures its own accuracy against a demo shop with
planted bugs.

## Product principle: quality first (D111)
- The agent is designed to find as many real, verified bugs as possible. Customers pay model
  costs with their own API keys, so we don't trade quality for lower token cost. Cost
  optimisation comes later, and only where quality stays the same, measured on the benchmarks.
- Development cost is separate: tests run on the fake model at $0, and the owner's evaluation
  runs use the owner's Claude login. Never spend API credits without asking.
- Earlier choices made to keep runs cheap (text-only perception, small step budgets, Haiku as the
  default) are to be revisited under this principle.

## Layout
- `apps/web` — Next.js (App Router, TypeScript, Tailwind, shadcn/ui) dashboard + API. Prisma owns the DB schema.
- `apps/worker` — Python (uv, Playwright, pytest, ruff, Pydantic, SQLAlchemy). Deterministic checks, agent loop, replay.
- `apps/demo` — Vite + React demo shop with planted bugs (5173) and a clean build (5174); bugs listed in `bugs.json`.
- `apps/demo2` — holdout app for the benchmark (5175, clean 5176): same kinds of bugs, never used to tune the agent.
- `docker-compose.yml` — local Postgres, the only link between web and worker.

## Commands (from the repo root)
- `npm run setup` — install everything (Node packages, Python env, Chromium for Playwright)
- `npm run db:up` — start Postgres in Docker
- `npm run dev` — run web (3000), demo (5173) and worker together
- `npm test` / `npm run lint` — all tests / all lint + type checks

## How to work with me (the owner is learning; this matters more than speed)
- Explain the plan and any new concept BEFORE writing code. Wait for a go-ahead on anything non-trivial.
- One feature per change. Keep diffs small enough to read in a few minutes.
- Small, single-purpose functions with tests. A bug fix starts with a failing test.
- The AI core is the owner's to write: the agent loop, system prompt, bug-judging logic and benchmark matching.
  In those areas, review, suggest and explain; don't write the implementation unless explicitly asked.
- Boilerplate (config, UI components, DB schema, deployment) you can write freely.
- Never commit secrets. Config comes from `.env` (see `.env.example`).
- After each session, suggest 2–3 lines for `DEVLOG.md`.

## Overnight run
When the owner starts an unattended overnight run, the PART B rules in `docs/PRODUCT_BRIEF.md`
apply and override "wait for a go-ahead" and "the AI core is the owner's to write", for that run
only. In short:
- Don't ask or wait. Make the reasonable choice and record it in `docs/DECISIONS.md`
  (decision, alternatives, why).
- Work strictly in milestone order (M1–M9). After each milestone: run its acceptance check, show
  the output, update `docs/PROGRESS.md`, commit, push to `demo-v1`. Never push to main, never
  force-push, never rewrite history.
- Blocked on the owner → write it under "Needs me" in `docs/PROGRESS.md`, then continue with what
  can be done.
- Stay inside this repo: no deploys, no paid sign-ups, no shell config or global settings changes.
- Unit tests always use FakeClient. Real model calls only for acceptance checks and the benchmark.
  Keep "Spend tonight" current; at $10 of Claude spend, stop real Claude calls.
- Keep `docs/WALKTHROUGH.md` current: per component, what/how/why, weak spots, 3 interview Q&As.
- End the night with a `DEVLOG.md` entry.

## Unattended run 2 (branch `agent-v2`)
The owner's plan and ground rules for the second unattended run are in
[`docs/RUN_PLAN_2.md`](docs/RUN_PLAN_2.md). For that run only, its rules override "wait for a
go-ahead" and "the AI core is the owner's to write".

## Unattended run 3 (branch `agent-v3`)
Goals and acceptance checks: [`docs/RUN_PLAN_3.md`](docs/RUN_PLAN_3.md). Same override rules as run 2,
plus at most one claude-cli benchmark run (H7).

## Run 4 (branch `agent-v4`)
Goals and acceptance checks: [`docs/RUN_PLAN_4.md`](docs/RUN_PLAN_4.md); the path to a sellable
product: [`docs/ROADMAP.md`](docs/ROADMAP.md). The owner is around: questions as numbered plain
text in chat, never blocking. Same override rules as run 3 for the AI core (J1 only).

## Run 5 (branch `agent-v5`)
Goals and acceptance checks: [`docs/RUN_PLAN_5.md`](docs/RUN_PLAN_5.md). Same override rules as run 4;
the AI core may change in K1 and K2 (explained in `docs/WALKTHROUGH.md`).

## Run 6 (branch `agent-v6`)
Goals and acceptance checks: [`docs/RUN_PLAN_6.md`](docs/RUN_PLAN_6.md). Measure stronger Claude
models through claude-cli. Ask only about the owner's decisions (Pro limit or credits, product
behaviour, anything hard to undo), as numbered plain text, never blocking; decide the rest and
record it in `docs/DECISIONS.md`. Every claude-cli benchmark needs the owner's yes; a usage-limit
message stops it at once.

## Run 7 (branch `agent-v7`)
Goals and acceptance checks: [`docs/RUN_PLAN_7.md`](docs/RUN_PLAN_7.md). The owner's Settings there
are decisions already made; the agent loop may change for the early-finish fix, specs and flows.
Ask only about what the Settings don't cover, as numbered plain text, never blocking.

## Run 8 (branch `agent-v8`)
Goals and acceptance checks: [`docs/RUN_PLAN_8.md`](docs/RUN_PLAN_8.md): the API path, the
failing-journey recheck, confidence intervals and a real-world benchmark (`docs/REAL_WORLD.md`).
Merged in PR #13 (2026-11-17).

## Run 9: deep mode (stacked branches `deep-*`)
Goals, the owner's settings and acceptance checks: [`docs/RUN_PLAN_9.md`](docs/RUN_PLAN_9.md).
A second agent engine next to the current loop, built for quality first. The AI core may change
for deep mode (the owner's go-ahead); every PR explains itself in plain language. Questions that
aren't the owner's to answer go to [`docs/OPEN_QUESTIONS.md`](docs/OPEN_QUESTIONS.md) with the
choice made. Paid or real evaluation runs always need the owner's OK first.

## Run 10 (branch per feature, 2026-12-05)
The owner's decisions after run 9 are D122 in `docs/DECISIONS.md` (deep review accepted, matcher
rules a–c, bug 3's 404 page, tap targets at WCAG AA 24 px, B4 and B6 deliberate). Steps: open
questions 7–9, the matcher rules and a re-score, demo shop benchmark v3, evaluation runs on the
owner's Claude login (never the API key), then passive API checks (`docs/RUN_PLAN_10.md`).
Questions go to `docs/OPEN_QUESTIONS.md` with the choice made; each feature is its own PR, not
merged by the agent.

## Current phase
**Run 10 and the owner's calls after it, all merged (2026-12-06, PRs #37–#51).** The product is
called **Shakedown** (PR #36). Principle D111, quality first: find as many real, verified bugs as possible; cost
optimisation only where quality stays the same. Demo v1 and runs 2–10 are all merged into `main`.
The license is FSL-1.1-ALv2 since PR #10; versions up to commit 5faa299 were MIT. Deep mode
(Sonnet 5.5 through the Agent SDK), benchmark v4 (2026-12-09): shop recall 69% / AI-only 56%,
precision 92% (bug 8 found but lost at verification); holdout 100% (4/4 AI-only); clean false
alarms 1.0 / 0.0; real world, recognised 5 of 6 bugs (the loop 1 of 6). Haiku 5.5 stays
the default agent of the loop (D91, D92, D104). The owner's calls after run 10 are D130: rule b
tightened and every result re-scored, console warnings once per problem, benchmark v4 (D131),
merged in PRs #48–#51.

**After benchmark v4 (2026-12-10 to 12-15, PRs #56–#67 merged):** verification fixed (D132–D135):
deep mode on the shop 78% AI-only / 85% / 100% precision in two runs, nothing found lost at
verification; deliberate behaviour (B4) listed apart, B6 counted. The verification
judge sees the replayed steps since D136 (#64). **Open:** bug 12 never found; logout (bug 11)
unreachable under the saved sign-in (the owner's call). Rule-b matches stay hand-checked (OPEN_QUESTIONS 15).
A1, A2 and A5 (sideways shifts, dead clicks, read-only mode; D137–D142) merged in #65–#67.

**Missed bug classes (2026-12-15 to 12-25, PRs #68–#77, merged 2026-12-30):** the click
point (D143), evidence and replay (B1/B2, D144), stale deploys (A7, D145), API efficiency (A3,
D146), content vs UI (A4, D147), localisation (A6, D148), inputs that ignore typing (A8, D149),
interaction hazards (A9, D150), the focus (B3, D151); the shop has 22 planted bugs. **Next:**
benchmark v5 (`docs/RUN_PLAN_11.md`), which waits for the owner's yes; the open calls are
listed at the end of that plan.

**Project review (2026-12-30):** every document checked against the code and updated. The passive
scan's click on whatever covers a link (D152) and the repeated click on another control in the same
place (D153) are fixed (2026-12-31), and so is `docker-compose.prod.yml`, which dropped 36 settings (D154): **a new
setting goes into that file too**, or `tests/test_prod_compose.py` fails. No known defect of the
review is open; the dependency updates wait for the owner's go-ahead (`docs/PROGRESS.md`).
