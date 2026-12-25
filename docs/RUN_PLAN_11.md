# Run 11 plan: benchmark v5 (a plan only; nothing runs until the owner says yes)

Written 2026-12-25 after the missed-bug-class groups (PRs #68 onward, D143–D151). Every run below
uses the owner's Claude login through claude-cli (`DEEP_AUTH=cli`, `LLM_PROVIDER=claude-cli`,
the subprocess without `ANTHROPIC_API_KEY`): $0 charged, costs are API-equivalent estimates. A
usage-limit or credit message stops the run at once.

## What v5 measures

- **The shop (apps/demo)** now has 22 planted bugs. v5 adds nine, all `deterministic` (the free
  checks find them whichever model runs), each from one new detector:
  14 a buy box that shifts sideways on a phone (A1, D137) · 15 Log in dead once the page is
  scrolled (A2, D138) · 16 missing static files answered with the HTML page, HTML not
  cache-controlled (A7, D145) · 17 a 150 KB answer polled every 15 s · 18 a GET three times per
  page load · 19 internal fields in a public answer (A3, D146) · 20 a footer link that leads home
  (A4, D147) · 21 a map that takes the mouse wheel · 22 a floating button over a link on a phone
  (A9, D150).
  The localisation bugs (A6) wait for the owner's OK on a second shop language (D148).
- **AI-only recall stays over the same 9 shop bugs as v4** (5–13; bug 8 stays `agent`, D142), so
  it compares directly with v4's 56% (deep, before the verification fixes) and 78% (deep, after
  D132–D134), and the loop's 33%.
- **The holdout (apps/demo2) is unchanged** (6 bugs): its numbers compare directly with v4's.
- **Clean builds:** false alarms per run, deterministic and agent. Known before running: the
  holdout's clean build gets one deterministic false alarm from A7 (its dev server answers a
  missing `/src/` file with the page; D145 proposes a hashed-bundle gate, the owner's call).
- **What changed for the agents:** B1/B2 (pictures, replay that restores scroll and clicks like
  a visitor, D144), A8 (the agents are told when a field ignored typing, D149), B3 (deep mode gets
  the focus and the new checklist techniques, D151). Benchmarks run without a focus, so B3's
  focus part isn't measured here; its checklist part is.

## Runs

| Step | What | Command | Runs | Time (est.) | API-equivalent (est.) |
|---|---|---|---|---|---|
| 0 | $0: the deterministic checks on all four builds | `worker scan` ×4 | 4 | 5 min | $0 |
| 1 | Deep mode (Sonnet 5.5), shop | `bench --engine deep --runs 2 --holdout-runs 0` | 2 + clean | 30–60 min | ≈ $4.5 ($1.2–1.6 a run) |
| 2 | Deep mode, holdout | `run-local` ×2 + clean, `score-runs --holdout` | 2 + clean | 20–40 min | ≈ $2.5 ($0.7–0.9 a run) |
| 3 | The loop (Haiku 5.5), both apps, holdout first | `bench --runs 3 --holdout-runs 2 --holdout-first` | 5 + 2 clean | 30–45 min | ≈ $0.8 ($0.11 a run) |
| 4 | A8 measured on the loop: the same as step 3 at the A6 commit (before A8) | the same, on `localisation` | 5 + 2 clean | 30–45 min | ≈ $0.8 |
| | **In all** | | **22 runs** | **about 2–3.5 hours** | **about $9** |

- Judge: gemma4:12b pinned (local, $0), as for v2–v4, so results compare; rule-b matches
  hand-checked (OPEN_QUESTIONS 15).
- Every crawl now runs the CTA matrix and a 40 s idle watch (A3): about a minute per crawl, in
  the times above.
- Step 4 alternative at $0: the loop with gemma4:12b as the agent too, both commits, 2 + 2 runs
  each, about 4 hours of machine time (D149). Noisier, but free.
- Optional, only on request: one deep shop run with Opus 5.5 (≈ $5–7).

## How v5 is compared with v4

- Per app and engine: AI-only recall (Wilson 95%), recall, precision, clean false alarms, cost per
  run, next to the v4 rows in `docs/BENCHMARKS.md`.
- The shop's recall now has 22 bugs in its denominator (13 deterministic): reported apart from
  AI-only recall, never mixed into the v4 comparison.
- A change is kept only if the holdout doesn't drop and clean false alarms don't rise
  (MISS_ANALYSIS). For A8 that is step 3 against step 4.
- The free part (step 0) is reported first: which planted bugs the deterministic checks find with
  no model at all.

## Holdout variants proposed (in DECISIONS, not built; the owner's OK first)

- D137: a booking price box with `overflow: hidden` and a too-wide field that shifts on a phone.
- D138: a sticky header whose "My bookings" is covered by a copy once scrolled.
- D145: HTML without Cache-Control, a hashed bundle whose folder falls back to the page.
- D146: the room list polling a large availability answer; the booking page fetching a room twice.
- D147: a footer "Cancellation policy" link that leads to the room list.
- D148: a Spanish room page with an untranslated "Check-in" label.
- D150: a hotel map that zooms on the wheel; a fixed "Book now" bar covering the list's last link.

Adding them would make the holdout a new version (v6 for the holdout), not comparable with v4.

## Waiting on the owner

1. Yes or no to running steps 1–4 (about $9 API-equivalent on the Pro login, 2–3.5 hours).
2. Step 4 on claude-cli or at $0 with gemma4:12b.
3. A7's hashed-bundle gate (D145).
4. A second shop language for A6's planted bugs (D148).
5. Which holdout variants to build, if any.
