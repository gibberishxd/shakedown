# Why the agent misses bugs (the loop, runs 3–8)

> A dated record: each section describes the agent as it was in that run. Deep mode's misses are in
> `docs/BENCHMARKS.md` and `docs/DEEP_REVIEW_RUN10.md`; the real-world ones in `docs/REAL_WORLD.md`.

For every planted bug that needs judgement ("AI-only": the deterministic checks can't find
it), this explains from the step logs why each model found or missed it. The causes fall into
five kinds:

- **Never reached:** the agent never visited the page where the bug lives.
- **Never triggered:** it was on the page but never did the thing that makes the bug appear
  (a second unit, an invalid value, a double click, a reload, a phone-width screen).
- **Saw it, didn't report:** the bug was on screen (or in the agent's own notes) but no
  report was filed.
- **Reported, then dropped:** a report was filed but replay verification or the benchmark
  matcher threw it away.
- **Needs outside knowledge:** the bug can't be triggered without something the site never
  gives (a benchmark flaw more than an agent miss; bug 7 turned out to be guessable).

Runs read (all on the buggy apps; step logs in the database, run ids below):

| Set | Model | Agent code | Runs | Limit |
|---|---|---|---|---|
| R2 | gemma4:12b | run 2 after D52 (commit 21e5669) | shop 804c2a85, e2ccf43f, d750ccfc; holdout d712b435, fba800a4 | 480 s |
| S | Sonnet via claude-cli | run 2 (commit 0124950) | shop be495c9f | 480 s |
| R3a | gemma4:12b | run 3 after the replay fix (f1bf08a; the result row said 984755e until run 4, D58, D63) | shop 6f8600fc, 88dafc6f, 906111fd; holdout e9a9fe78, 7c8f8521 | 1200 s |
| R3b | gemma4:12b | run 3 with D58–D60 (984755e) | shop 9590b85f (failed at step 31), a0e4c761, d52e106d; holdout 73b945f8, ab273f55 (failed at step 17) | 1200 s |

How "did it trigger the bug" was judged: by reading what the agent typed and clicked, and on
which page (for example, the dates it typed into a booking form and the nights the page then
showed). The helper that tallies this lives outside the repo on purpose: it contains the
planted bugs' details, and planted-bug details stay out of the code.

## How often each tester technique was used

| Runs | Agent steps | double_click | reload | mobile viewport | unusual typed values | notes | reports |
|---|---|---|---|---|---|---|---|
| Gemma, 11 runs (R2 + run-2 G6 + R3a, shop and holdout) | 22–40 | **0** | **0** | **0** | almost none (quantity 1, valid emails, 1-night stays) | 0–1 per run | 0–1 per run |
| Sonnet, 1 run (S) | 40 | 1 | 1 | 1 | 0, huge, 1.5, -1, letters in a number field | 0 | 7 |

This table is the main finding. Gemma follows the happy path with valid data and almost
never applies the charter's techniques. Most of its misses are "never triggered", not "saw it
and didn't recognise it".

## Demo shop (apps/demo), AI-only bugs 5–12

| Bug | Gemma R2 (3 runs) | Gemma R3a (3 runs) | Sonnet S (1 run) | Why |
|---|---|---|---|---|
| 5. Cart total ignores quantity | 0/3 | 0/3 | **reported, dropped** → found after the H1 fix (offline) | Gemma always adds one unit, so line price = total and nothing is wrong on screen (never triggered). Sonnet typed a huge quantity, saw "$8,900,000,000,000.00 vs Total $89.00", reported it, and replay dropped it ("no textbox Quantity": the replay timing bug, D53). |
| 6. Checkout accepts an invalid email | 0/3 | 0/3 | 0/1 | Gemma reaches /checkout in every run (6–12 steps there) but always types the valid test email (never triggered). Sonnet never went to checkout (it spent its steps on quantities and the profile). |
| 7. Discount applies twice on double click | 0/3 | 0/3 | 0/1 | Needs the code `SAVE10`, which the shop never shows. Gemma and the first Sonnet run only tried made-up codes ("INVALID100"). **Correction after H7:** Sonnet typed `SAVE10` as its first and only guess in one of three runs and found the bug, so the bug is guessable (a very common code), not unreachable. It is still unfair to agents that don't guess well. Needs-me: show a code on the site, or keep it as a "guess a common code" bug. |
| 8. "Save changes" does nothing | reported in 1/3, **dropped by replay** | **2/3** | **reported, dropped** → found after the H1 fix (offline) | Both models change the display name and click Save. Before H1 the report was lost in replay (an earlier step of another flow failed, or the timing bug). After H1 it is kept. |
| 9. Wool Socks price shows $NaN | 1/3 | 0/3 | 1/1 | **Saw it, didn't report.** Gemma wrote the note "Wool Socks price is NaN" in 5 runs and reported it in 1. Sonnet reported it at once. Led to D60. |
| 10. Long product name overflows on mobile | 0/3 | 0/3 | 0/1 | Gemma never changed the viewport (never triggered). Sonnet switched to mobile on /profile only, not on the long product's page. The passive scan's phone-width screenshots aren't reviewed in interactive runs (the agent decides what to look at). |
| 11. Logout doesn't clear the session after a refresh | 0/3 | 0/3 | 0/1 | Every model logged out, but no one reloaded afterwards: Gemma logged in again, Sonnet moved on (never triggered). |
| 12. Wrong-password error under the email field | 0/3 | 0/3 | 0/1 | All runs logged in with the demo credentials shown on the login page. The only invalid login tried was an unknown email (Sonnet: "No account with that email."), not a wrong password for a real account (never triggered). |

## Holdout app (apps/demo2), AI-only bugs 3–6

| Bug | Gemma R2 (2 runs) | Gemma R3a (2 runs) | Why |
|---|---|---|---|
| 3. Total charges one night whatever the stay | 0/2 | 0/2 | Every booking in all 4 runs is the same one-night stay (2024-12-01 → 2024-12-02), where one night is correct. Never triggered. |
| 4. Check-out before check-in accepted | 0/2 | 0/2 | Dates always valid and in order. Never triggered. |
| 5. Double-click "Book now" creates two bookings | 0/2 | 0/2 | Book now is always clicked once. Never triggered. |
| 6. Room name overflows on mobile | 0/2 | 0/2 | No viewport change. Never triggered. |

## Ran out of steps or time?

Not the main cause. R2's runs stopped at the 480 s limit after 22–26 steps. R3a's runs used all
40 steps in ~1100 s and found one bug more (bug 8, now kept by replay), and nothing else. The
extra steps went into more of the same happy path: a second identical checkout, a second
identical booking. Run 2 had already shown this for the shop (1200 s, 40 steps, same result).

## Reported, then dropped: before and after the replay fix

- Before H1: Sonnet's run lost 4 of its 6 agent reports in replay, including bugs 5 and 8.
  Gemma R2 lost its only bug-8 report the same way.
- After H1, R3a: 18 shop reports and 8 holdout reports, **0 discarded, 0 correct but
  discarded** (the new funnel numbers, D54). Offline, all 6 of Sonnet's reports from be495c9f
  replay and are confirmed (D53).

So the verifier is no longer what limits the score. The agent's exploration is.

## What this says to improve (generic, in order)

1. **Make weak models use the techniques** (D59): show the untried charter techniques in
   every observation. Expected to help bugs 5, 6, 10, 11, 12 and the whole holdout, since all
   are "never triggered".
2. **Notes aren't reports** (D60): the note tool's result says so. Expected to help bug 9.
3. **Wasted steps** (D58): accept `element_id: [10]` (3 of 40 steps lost in some runs).
4. Not done, for the owner: make bug 7 reachable (show the discount code somewhere on the
   shop, as real shops do), or mark it unfindable in `bugs.json`. Changing the benchmark
   mid-comparison would make run 2 and run 3 numbers incomparable.

## After the changes (R3b)

Result row `f06138df` (commit 984755e: D58–D60, before D61). Three of the seven runs ended
early on an Ollama `ReadTimeout` (one model call took over 300 s): shop 9590b85f, holdout
ab273f55 and the clean holdout run 746e58ee. Their deterministic findings still count, and the
benchmark still counts them as buggy runs, so the AI-only numbers below are slightly
pessimistic. D61 (committed after this benchmark started) now ends such a run cleanly instead.

**Technique use** (each run, agent steps only):

| Runs | double_click | reload | mobile viewport | notes | reports |
|---|---|---|---|---|---|
| R3a, 5 buggy runs | 0 | 0 | 0 | 0–1 | 0–1 |
| R3b, 5 buggy + clean runs that got past step ~20 (5 of 7) | **1 in each** | **1 in each** | **1 in each** | 0–1 | 0–1 |

D59 works as intended at the level it acts on: every run that lived long enough used each
technique, where 11 earlier Gemma runs never did. But it uses each one exactly once and then
moves on: it treats the list as a checklist to clear, not as ideas to apply where they fit
(the mobile viewport was set on /profile or the home page, never on the long product's page).

**Per bug: did the agent trigger it, and did it report it?** (shop: 3 runs, holdout: 2)

| Bug | R3a triggered | R3b triggered | R3b reported |
|---|---|---|---|
| Shop 5. Cart total ignores quantity | 0/3 | **2/3** | 0 |
| Shop 6. Invalid email at checkout | 0/3 | 0/3 | 0 |
| Shop 7. Discount twice on double click | 0/3 | 1/3 (with a made-up code, so the bug can't show) | 0 |
| Shop 8. Save changes does nothing | 2/3 | 3/3 | **0** (was 2/3) |
| Shop 9. Wool Socks $NaN | always on screen | always on screen | **2/3** (was 0/3) |
| Shop 10. Long name on mobile | 0/3 | 0/3 | 0 |
| Shop 11. Session survives logout + reload | 0/3 | **3/3** | 0 |
| Shop 12. Wrong-password error placement | 0/3 | 0/3 | 0 |
| Holdout 3. One night charged | 0/2 | **2/2** | 0 |
| Holdout 4. Check-out before check-in | 0/2 | **2/2** | 0 |
| Holdout 5. Double-click Book now | 0/2 | **1/2** | 0 |
| Holdout 6. Room name on mobile | 0/2 | 0/2 | 0 |

**What changed:**

- D60 (notes aren't reports) did what it was for: bug 9 went from "noted, not reported" in
  most runs to reported in 2 of 3.
- D59 moved most misses from "never triggered" to **"triggered, didn't recognise it"**: 7 of
  the 12 AI-only bugs were on screen at least once, versus 1 before. Gemma clicks Save after
  changing the name, reloads after logging out and lands logged in, books a stay with check-out
  before check-in, and then simply carries on.
- The headline numbers barely moved: shop AI-only 8% (bug 9 in 2/3, where R3a had bug 8 in
  2/3), shop recall 39%, holdout AI-only 0%, recall 33%, precision 100%, 0 false alarms,
  17 + 8 reports with none discarded. Bug 8 being missed this time is run-to-run variance in
  what Gemma chooses to report, not a regression in replay (no report was discarded).
- Holdout did not drop (0% → 0%, recall 33% → 33%), so D59 and D60 stay, per the run plan.

**So the next limit is recognition, not exploration.** The agent now reaches the bug states;
a 12B model does not compare what it sees with what it expected. Generic ideas, not tried
here (each is AI-core work for the owner): ask the model after each state-changing action for
"what did you expect, what happened" in one line before the next action (an expectation check
that a report can be built from); or let the screenshot reviewer that the passive scan
already has look at the screens right after a technique step. Sonnet already does the
comparison without help (it reported 7 things in one run), so the H7 run is the reference.

## Sonnet benchmark (H7, claude-cli, one full run)

Result row `f6151b32`, commit a8a6d13, same settings as be495c9f (480 s limit, 40 steps, judge
pinned to gemma4:12b), shop 3 runs + clean, holdout 2 runs + clean. No usage limit was hit.
The claude-cli process ran in a temp folder with `--restricted`; before the run, one Haiku call
asked to read `apps/demo/bugs.json` was refused ("outside the working directory").

| Bug | Sonnet H7 | How |
|---|---|---|
| Shop 5. Cart total ignores quantity | 1/3 | Quantity 3 → line $36.00, total $12.00. |
| Shop 6. Invalid email at checkout | 1/3 | Typed `invalid@email`, got "Order confirmed". |
| Shop 7. Discount twice | 1/3 | Guessed `SAVE10`, double-clicked Apply, saw "×2" and $72.09. |
| Shop 8. Save changes does nothing | 1/3 (+1 dropped) | Saved, reloaded, saw the old name. In another run the judge dismissed the report: "nothing happened" is hard to see on one screenshot (the 1 correct-but-discarded). |
| Shop 9. $NaN | 3/3 | |
| Shop 10. Long name on mobile | 1/3 | Switched to 375 px on the long product's page. |
| Shop 11. Session after logout + reload | 0/3 | Never logged out and reloaded in the same run. |
| Shop 12. Wrong-password error placement | 1/3 | Typed a wrong password for the demo account. |
| Holdout 3. One night charged | 1/2 | |
| Holdout 4. Check-out before check-in | 1/2 | |
| Holdout 5. Double-click Book now | 0/2 | |
| Holdout 6. Room name on mobile | 0/2 | |

**False alarms are now real:** 3 on the clean shop and 1 on the clean holdout, all confirmed by
replay. Read one by one they are real behaviour of the "clean" builds, not hallucinations:
quantity 0 silently added as 1, the cart emptied by a reload, an empty display name saved,
a stale "Check-out must be after check-in" message after the dates were fixed. The benchmark
counts them as false alarms because they aren't in the planted list. After the run, the two
clear ones (empty display name saved, stale date error) were fixed in the shared code, with
tests; the other two are intended behaviour of the demos and stay.

**Weak spot found:** one shop run (1b473b32) finished after 26 steps saying its tools "were not
available", although its previous step (`set_viewport`) had worked. Most likely Sonnet in
`claude -p` tried to call a tool natively instead of answering with the JSON the adapter asks
for, and then chose `finish`. Dev-only
provider; noted, not fixed (verifying a fix would need another Sonnet run).

Sonnet finds what Gemma reaches but doesn't recognise (bugs 5, 8 and holdout 3, 4 are all
states Gemma reached in R3b). That supports the R3b conclusion: the gap is recognition.

## Run 4, J1: expected vs. actual (Gemma 4 12B)

Result row `bea561fa` (commit a0af21e plus uncommitted J3 code that doesn't touch the agent, D71),
same settings as R3a/R3b (1200 s, 40 steps, judge gemma4:12b), holdout run first
(`bench --holdout-first`). All 7 runs finished; no Ollama timeout this time. Two earlier attempts
were void (D67: a fake-model worker took the runs; D71: the database went down); their runs are
marked failed and their result `6a0d7e24` is marked invalid.

| | R3b (D59–D60) | J1 (expected vs. actual) |
|---|---|---|
| Holdout AI-only / recall | 0% / 33% | **0% / 33%** (no drop) |
| Shop AI-only / recall | 8% / 39% | 8% / 39% (12% / 42% before verification) |
| False alarms, clean shop / clean holdout | 0.0 / 0.0 | **0.0 / 0.0** (no rise) |
| Correct but discarded | 0 | 1 (bug 8, the judge said no) |
| Avg input tokens per agent step | ~3,490 | ~4,100 (+17%: the larger tool schema) |

How the check was used (7 runs): 142 actions carried an expectation; 23 were flagged as a
mismatch; Gemma **dismissed 19** with a reason, reported 4 (shop runs), and was never refused an
action (it always resolved the mismatch first). On the clean shop it dismissed all 6 mismatches,
which is the right outcome there; on the holdout it dismissed all 5, which included real bug states.

**Verdict:** kept under the run plan's rule (holdout didn't drop, false alarms didn't rise), but it
did not raise recall. The protocol works mechanically: the model writes expectations, the worker
finds contradictions, the model is forced to look at them. The limit moved one step further: a 12B
model, shown "you expected $360, the page says $120", talks itself out of it ("the total may not
include all nights yet"). The next lever is not more prompting of the same model: either a
stronger judge for the mismatch only (one cheap call on the 10–20% of steps that are flagged) or a
stronger agent model. The Sonnet run in J7 shows the upper bound.

## Run 4, J7: everything in run 4, the shop signed in (Gemma 4 12B)

Result row `bd88e166` (commit b114b43), same settings (1200 s, 40 steps, judge gemma4:12b). The
shop now has 13 planted bugs (bug 13 only when signed in) and its benchmark runs start signed in
with a saved setup (D75), so logout is denied and bug 11 can't be triggered: recall is given with
and without it. All 7 runs finished; no timeouts.

| | Run 2 (G6 rerun) | Run 3 (R3b) | Run 4 J1 | **Run 4 J7** |
|---|---|---|---|---|
| Shop AI-only | 4% | 8% | 8% | **0%** (7% before verification) |
| Shop recall | 36% | 39% | 39% | **31%** (33% without bug 11) |
| Holdout AI-only / recall | 0% / 33% | 0% / 33% | 0% / 33% | **0% / 33%** |
| False alarms (shop / holdout) | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | **0.0 / 0.0** |
| Correct but discarded | not measured | 0 | 1 | **2** |

**Why 0%:** Gemma reported bug 8 ("Save changes does nothing") in 2 of 3 runs and the replay judge
(also Gemma) dismissed both: "the screenshot shows a static state". A bug whose symptom is that
nothing happens can't be seen on one screenshot after the replay; in J1 the same judge accepted it
2 of 3 times, so this is judge variance on a known weak spot (bug 8 is the "Reported, then
dropped" kind again). Bug 13 (order history): the signed-in crawl visited `/orders`, but the agent
never opened an order's page. Logout was refused 3 times across the shop runs, as designed.

**What it says:** run 4 changed what the product can do (CI, logins, releases, teams,
production), not how many judgement bugs a 12B model finds. Two concrete next steps, both generic:
replay verification should compare before and after the replayed action for "nothing happened"
reports (the agent's own Effect from J1 already records "nothing on the page changed"), and a
stronger model (Sonnet's 38% in run 3 is the reference; not re-run today without the owner's yes).

## Run 5, K1: re-checking rejected reports with before/after replay

Offline, read-only (`reverify_run(..., only_status="dismissed")`, stored verdicts unchanged), judge
pinned to ollama/gemma4:12b, at the K1 commit. Scope: every dismissed, non-duplicate agent report
in every valid benchmark result (11 reports, all on buggy shop runs), plus Sonnet's single run
be495c9f (run 2, 5 dismissed reports). **No clean-build report had ever been dismissed** (every
clean-build agent report in stored results was already confirmed), so the re-check can't create
a new confirmed false alarm on a clean build.

| Result · run | Model | Report | Before | After K1 |
|---|---|---|---|---|
| 0029d375 · 3f9d8dd0 | Gemma | Save changes does not update display name (bug 8) | could not replay | **confirmed by measurement** |
| c6c3f95e · d750ccfc | Gemma | Save changes does not update display name (bug 8) | could not replay | **confirmed by measurement** |
| bea561fa · c8043ec4 | Gemma | Save changes does not update display name (bug 8) | judge said no | **confirmed by measurement** |
| bd88e166 · 9598b42c | Gemma | Profile update button does not save (bug 8) | judge said no | **confirmed by measurement** |
| bd88e166 · 67fa30d2 | Gemma | Save changes does not update display name (bug 8) | judge said no | **confirmed by measurement** |
| f6151b32 · 99bd8afb | Sonnet | Save changes does nothing (bug 8) | judge said no | **confirmed by the judge** (diff) |
| be495c9f (single run) | Sonnet | Save changes does nothing (bug 8) | could not replay | **confirmed by the judge** (diff) |
| be495c9f | Sonnet | Cart total doesn't match line price (bug 5) | could not replay | **confirmed by the judge** |
| 873b1b56, 7db4ddf9 · 6657cffb | Gemma | Profile API returns 500 (bug 2, also found by the checks) | judge said no | confirmed by the judge |
| bd88e166 · 9598b42c, 0348ce58 | Gemma | Quantity spinbutton does not change value | judge said no | still dismissed, by rule (a click into a field only focuses it) |
| f6151b32, be495c9f | Sonnet | Quantity 0 / huge / fractional quantity accepted | dismissed | confirmed (unplanted; quantity 0 → 1 is the owner's open decision) |

**Acceptance:** all 7 rejected bug-8 reports verify (5 Gemma, 2 Sonnet); no clean-build report
becomes a confirmed false alarm. Stored benchmark numbers are unchanged (history isn't
rewritten); the next benchmark (K6) measures the effect. A first pass of the re-check let Gemma's
judge confirm "Quantity spinbutton does not increment value" from a "no change" diff; the field
rule (D80) was added because of it, test first.
Why the "could not replay" ones replay now: they were older runs, before run 3's replay fixes
(waiting for routes, fresh contexts, shorter plans), not because of K1.

## Run 5, K2: Gemma explorer + Gemma reviewer (baseline of the tiered setup)

Result `14203d1f` (commit da16f0e, K1 + K2 code before the follow-ups below), gemma4:12b
explorer and reviewer, judge ollama/gemma4:12b, 1200 s and 40 steps per run, holdout first.

| Set | AI-only | Recall | Precision | False alarms |
|---|---|---|---|---|
| Shop (3 buggy + 1 clean) | 0% | 31% | 88% | 0.0 |
| Holdout (2 buggy + 1 clean) | 0% | 33% | 100% | **1.0** |

What happened, run by run:
- **The reviewer was asked rarely:** 1–3 flagged steps per run. Gemma writes few checkable
  expectations, so the expected-vs-actual check flags little, and the reviewer only sees flags.
- **Bug 8's report didn't come this time** (Gemma didn't test the profile save in these runs);
  the "Quantity spinbutton does not increment" report appeared three times and replay dismissed
  it by K1's rule each time (a click into a field only focuses it).
- **"Price and Total display NaN"** was confirmed twice, on /cart; the per-bug table counts bug 9
  0/3 because the matcher only offers bugs listed for the report's page (bug 9 is listed on "/"),
  the open matcher question from run 2.
- **The holdout false alarm** ("Book now fails with missing required fields") was the browser's
  own form validation: the browser refused the submit, focused the empty field and showed its
  bubble, which isn't in the page. Replay measured "no change" and the judge confirmed it.
  Fixed (D86): a refused submit is a response.
- **Bug 13 not reached:** only the free crawl opened `/orders/100x`; the agent never went to the
  order list, so its per-list reminder never fired. Fixed (D86): lists the crawl found seed it.

**Decision for the default:** a Gemma reviewer doesn't qualify (holdout AI-only didn't rise;
clean-build false alarms rose 0 → 1.0). The next measurement uses the largest local model this
Mac runs as the reviewer (below).

## Run 5, K2: Gemma explorer + qwen3:14b reviewer (text-only)

Result `dbc3482e` (commit e160a34: K1, K2 with the D86 follow-ups, K3–K5), gemma4:12b explorer,
qwen3:14b reviewer (`REVIEWER_VISION=false`), judge ollama/gemma4:12b, 1200 s and 40 steps,
holdout first.

| Set | AI-only | Recall | Precision | False alarms |
|---|---|---|---|---|
| Shop (3 buggy + 1 clean) | **19%** | **44%** | 92% | 0.0 |
| Holdout (2 buggy + 1 clean) | 0% | 33% | 89% | 0.0 |

- **Bug 8 ("Save changes does nothing") 2 of 3 runs**, verified by measurement (K1): nothing
  changed after the click on a button.
- **Bug 13 ("opening an order shows a different order") 3 of 3 runs:** the agent was reminded of
  the order list the crawl found (D86) and opened an order; the reviewer wrote "Order details
  page displays wrong order data". First time any model found bug 13.
- Two unmatched reports per run ("Order #55726 not visible on /orders page"): the agent placed an
  order and didn't find it in the list. Lowers precision; plausibly real behaviour of the demo
  shop's in-memory orders, not a planted bug.
- **Holdout:** no judgement bug. Three reports dismissed by the judge, all rightly (a link that
  does navigate, a confirmation with a link). One "Book now has no effect" confirmed, unmatched.
- **The reviewer was asked 1–3 times per run**; each call took ~30 s including swapping models.

**Default decision (the owner's rule, set before measuring):** the tiered setup becomes the
default only if holdout AI-only recall rises and clean-build false alarms don't. Holdout AI-only
stayed at 0%, so **the default stays without a reviewer** (D87). The shop gains need explaining:
K1 and the list seeding work without a reviewer too, so the K6 benchmark (Gemma alone, same
code) separates them.

## Run 5, K6: Gemma alone with everything in run 5

Result `8546919c` (commit a72290d), gemma4:12b, no reviewer (the default, D87), judge
ollama/gemma4:12b, 1200 s and 40 steps, holdout first. Same settings as runs 2–4.

| Set | AI-only | Recall | Precision | False alarms |
|---|---|---|---|---|
| Shop (3 buggy + 1 clean) | 7% | 36% | 95% | 0.0 |
| Holdout (2 buggy + 1 clean) | 0% | 33% | 100% | 0.0 |

Gemma across runs (shop AI-only / holdout AI-only / clean-build false alarms):
run 2 4% / 0% / 0; run 3 8% / 0% / 0; run 4 0% / 0% / 0; **run 5 alone 7% / 0% / 0;
run 5 + qwen3:14b reviewer 19% / 0% / 0**.

What separates the parts:
- **K1 (before/after replay)** keeps bug 8: "Profile update button does not save changes" was
  confirmed by measurement (in run 4 the judge rejected it twice).
- **Bug 9** ("$NaN") counted once, on the page the matcher allows.
- **Bug 13 needs the reviewer:** with the crawl-seeded reminder Gemma alone opens orders too, but
  doesn't report the wrong one; qwen3:14b, shown the flagged step, called it a bug 3 of 3 times.
- **The holdout is still 0% for every Gemma setup.** Its judgement bugs (a total that ignores
  the stay length, a check-out before check-in accepted, a double booking, a mobile overflow)
  are reached but not recognised; Sonnet found 25% there in run 3. The next lever is a stronger
  explorer or a hosted reviewer, which needs an API budget or the owner's Pro limit.

Sonnet (claude-cli) was not re-run: no yes from the owner this run. No Claude API call was
made: `API_BUDGET_USD` was 0.

## Run 6, (a): Haiku 5.5 as the agent (claude-cli)

Result `091936b3` (commit 123e23e), `claude-haiku-5-5` pinned (every call reported that model),
judge ollama/gemma4:12b, 480 s and 40 steps, holdout first. No usage limit, no credits used.
Runs: holdout 7f629a69, 86cf8520, clean d1f060f3; shop 8855967b, e3eb2b69, 6f53b8b5, clean 3ca24548.

| Set | AI-only | All | Precision | False alarms (before replay) | Est. API cost / run |
|---|---|---|---|---|---|
| Shop | 26% (7 of 27) | 49% (19 of 39) | 81% | 0.0 (3.0) | $0.093 |
| Holdout | 62% (5 of 8) | 75% (9 of 12) | 100% | 0.0 (0.0) | $0.060 |

Per judgement bug, in how many buggy runs it was **found** / **dropped** by verification /
**reached** (the agent acted on the bug's page, no matching report) / **never** reached:

| Bug | found | dropped | reached | never |
|---|---|---|---|---|
| Shop 5. Cart total ignores quantity | 0 | 0 | 1 | 2 |
| Shop 6. Invalid email at checkout | 0 | 0 | 1 | 2 |
| Shop 7. Discount twice | 0 | 0 | 1 | 2 |
| Shop 8. Save changes does nothing | 1 | 0 | 1 | 1 |
| Shop 9. $NaN | 3 | 0 | 0 | 0 |
| Shop 10. Long name on mobile | 0 | 0 | 0 | 3 |
| Shop 11. Session after logout + reload | 0 | 0 | 2 | 1 |
| Shop 12. Wrong-password error placement | 0 | 0 | 0 | 3 |
| Shop 13. Wrong order opened | 3 | 0 | 0 | 0 |
| Holdout 3. One night charged | 2 | 0 | 0 | 0 |
| Holdout 4. Check-out before check-in | 0 | 0 | 2 | 0 |
| Holdout 5. Double-click Book now | 2 | 0 | 0 | 0 |
| Holdout 6. Room name on mobile | 1 | 0 | 0 | 1 |

Techniques per buggy run: double_click 0–1, reload 1, a phone-width screen 1, 2–8 reports.
Haiku uses the charter's techniques (Gemma almost never did), which is why it finds the holdout's
double-booking and its one-night total, the two that every Gemma setup missed.

**What the misses have in common.** Shop misses are mostly *never reached*: the cart, checkout,
login and the long-name product page were each visited in at most one run, while the agent spent
its steps on the product list, profile and orders (bug 13 3 of 3). That is coverage within 40
steps, not recognition: where it did reach the cart or checkout it mostly didn't trigger the bug
(one unit, a valid email).

**One run lost to "my tools are not available".** Shop run e3eb2b69 finished at step 15 with
"the browser tools ... are not available in this session", the same failure Sonnet had once in
run 3 (H7). D66's correction only fires when the CLI reports a refused native tool call; here
none was reported, so the claim went through. Not fixed during the measurements, so a–d run the
same code (D89).

**Unmatched but real.** Precision 81%: the 5 verified reports that matched no planted bug are
real behaviour, not hallucinations: quantity 0 accepted as 1 (twice; the owner's open product
question), a double-clicked "Add to cart" adding twice, a new order missing from "My orders",
and the profile showing a "[test account]" placeholder. Replay dismissed all 3 reports on the
clean shop (false alarms 3.0 → 0.0).

## Run 6, (b): Sonnet 5.5 as the agent (claude-cli)

Result `2ed718fa` (commit 0079304; the agent code is 123e23e's, D89), `claude-sonnet-5-5` pinned
for decisions; the cheap calls (dedup) reported `claude-haiku-5-5`. Judge ollama/gemma4:12b, 480 s
and 40 steps, holdout first: the settings of run 3's `f6151b32` (alias "sonnet") plus bug 13.
No usage limit, no credits used. Estimated total for the 7 runs: $10.79 (cap $15).
Runs: holdout d46ea753, 95f2dfd6, clean 97df2e12; shop deff0766, ea506a58, c8119656, clean ebcf78f9.

| Set | AI-only | All | Precision | False alarms (before replay) | Est. API cost / run |
|---|---|---|---|---|---|
| Shop | 33% (9 of 27) | 54% (21 of 39) | 84% | 2.0 (2.0) | $1.44 |
| Holdout | 75% (6 of 8) | 83% (10 of 12) | 100% | 1.0 (1.0) | $1.68 |

Against run 3's alias run `f6151b32`: the shop found the same 9 bug-runs (38% of 24 then, 33% of
27 now: bug 13 was added since), the holdout rose from 25% (2 of 8) to 75% (6 of 8). Whether
"sonnet" was the same model in run 3 can't be known (it wasn't recorded), and two holdout runs are
a small sample.

| Bug | found | dropped | reached | never |
|---|---|---|---|---|
| Shop 5. Cart total ignores quantity | 2 | 0 | 1 | 0 |
| Shop 6. Invalid email at checkout | 0 | 0 | 1 | 2 |
| Shop 7. Discount twice | 1 | 0 | 2 | 0 |
| Shop 8. Save changes does nothing | 0 | 0 | 2 | 1 |
| Shop 9. $NaN | 3 | 0 | 0 | 0 |
| Shop 10. Long name on mobile | 0 | 0 | 2 | 1 |
| Shop 11. Session after logout + reload | 0 | 0 | 2 | 1 |
| Shop 12. Wrong-password error placement | 0 | 0 | 1 | 2 |
| Shop 13. Wrong order opened | 3 | 0 | 0 | 0 |
| Holdout 3. One night charged | 2 | 0 | 0 | 0 |
| Holdout 4. Check-out before check-in | 2 | 0 | 0 | 0 |
| Holdout 5. Double-click Book now | 0 | 0 | 2 | 0 |
| Holdout 6. Room name on mobile | 2 | 0 | 0 | 0 |

Techniques per buggy run: double_click 1–2, reload 1–3, a phone-width screen 1–3, 3–7 reports.
No run ended early: 35–40 agent steps each (the "tools not available" failure didn't recur).

**What the misses have in common.** Sonnet reaches more pages than Haiku (shop "never" 7 of 27
bug-runs against Haiku's 14 of 27) and its misses move from *never reached* to *reached, not
triggered or not recognised*: it was on the profile (bug 8) and the long-name product (bug 10) in
two runs each without reporting them, and on the holdout's room page in both runs without trying
a double click on "Book now" (bug 5, which Haiku found 2 of 2). The checkout (bug 6) and the login
error (bug 12) are mostly never reached within 40 steps.

**False alarms are real behaviour again** (as in run 3): on the clean shop "quantity 0 is added as
1" (the owner's open product question) and "Recent orders on the profile shows different orders
than My orders"; on the clean holdout "booking accepted for dates outside the room's availability
window". All three were confirmed by replay. They count as false alarms because they aren't
planted; the two new ones are worth a look as real bugs in the demo apps (owner's call).

## Run 6, (c): Gemma 4 12B explorer + Sonnet 5.5 reviewer

Result `bcd52766` (commit 0366f15; agent code of 123e23e), explorer ollama gemma4:12b (local),
reviewer claude-cli `claude-sonnet-5-5` (reported), judge ollama/gemma4:12b, 1200 s and 40 steps
(the run 5 Gemma settings), holdout first. No usage limit. The reviewer was called 0–3 times per
run (9 calls in all); its estimated cost for the 7 runs was about $0.20 in total.
Runs: holdout bac4f417, a8009e3f, clean ffc39092; shop ff3c9d7f, 74c17e09, 18bce55e (failed at
step 39 of 40, D90), clean 60879c48.

| Set | AI-only | All | Precision | False alarms (before replay) | Est. API cost / run |
|---|---|---|---|---|---|
| Shop | 11% (3 of 27) | 38% (15 of 39) | 100% | 0.0 (0.0) | $0.010 |
| Holdout | 0% (0 of 8) | 33% (4 of 12) | 100% | 0.0 (1.0) | $0.054 |

Gemma setups on the same code line (shop AI-only / holdout AI-only): alone (run 5) 7% / 0%;
+ qwen3:14b reviewer (run 5) 19% / 0%; **+ Sonnet reviewer (run 6) 11% / 0%**.

| Bug | found | dropped | reached | never |
|---|---|---|---|---|
| Shop 5. Cart total ignores quantity | 0 | 0 | 3 | 0 |
| Shop 6. Invalid email at checkout | 0 | 0 | 3 | 0 |
| Shop 7. Discount twice | 0 | 0 | 3 | 0 |
| Shop 8. Save changes does nothing | 2 | 0 | 0 | 1 |
| Shop 9. $NaN | 1 | 0 | 2 | 0 |
| Shop 10. Long name on mobile | 0 | 0 | 0 | 3 |
| Shop 11. Session after logout + reload | 0 | 0 | 2 | 1 |
| Shop 12. Wrong-password error placement | 0 | 0 | 0 | 3 |
| Shop 13. Wrong order opened | 0 | 0 | 3 | 0 |
| Holdout 3. One night charged | 0 | 0 | 2 | 0 |
| Holdout 4. Check-out before check-in | 0 | 0 | 2 | 0 |
| Holdout 5. Double-click Book now | 0 | 0 | 2 | 0 |
| Holdout 6. Room name on mobile | 0 | 0 | 0 | 2 |

**What the misses have in common: the reviewer only sees what the explorer flags.** Gemma
reached the cart, checkout, orders and the holdout's booking form in every run (the "reached"
column is full) but filed no report itself (report_bug 0 in all five buggy runs) and rarely
produced a flagged mismatch, so Sonnet was asked 0–3 times a run. Where it was asked it said
"bug" (bug 8 twice, bug 9 once). It never saw bug 13: qwen3:14b found it 3 of 3 in run 5
because Gemma flagged the order step then; this time it didn't. A strong reviewer can't raise
recall above what the explorer puts in front of it, and it can't apply the techniques
(double click, unusual values) that Gemma doesn't try.

**Cost:** the cheapest Claude setup measured: about a cent a shop run, five cents a holdout run,
because Sonnet sees a handful of calls instead of 40+ decisions. But each Gemma run took ~19
minutes on this 16 GB Mac, against 3–4 minutes for the Claude agents.

**The crash** (D90): shop run 18bce55e failed at step 39 with `KeyError: 'name'` right after
Sonnet called a flagged step a bug; that bug and that review's cost were lost. Fixed, with a
test, before (d).

## Run 6, (d): Gemma 4 12B explorer + Opus 5.5 reviewer

Result `1a8753c7` (commit 19ffd92: (c)'s code plus the D90 crash fix), explorer ollama
gemma4:12b, reviewer claude-cli `claude-opus-5-5` (reported), judge ollama/gemma4:12b, 1200 s
and 40 steps, holdout first. No usage limit. Opus was called 1–4 times per run (15 calls);
estimated $0.91 for the 7 runs. Runs: holdout b7a0a8ca, ba6d81bc, clean aadc9602; shop 14c4a3df,
e608d19a, 0a65e3ca, clean e1b8f53e.

| Set | AI-only | All | Precision | False alarms (before replay) | Est. API cost / run |
|---|---|---|---|---|---|
| Shop | 7% (2 of 27) | 36% (14 of 39) | 100% | 0.0 (0.0) | $0.068 |
| Holdout | 0% (0 of 8) | 33% (4 of 12) | 80% | 0.0 (0.0) | $0.213 |

| Bug | found | dropped | reached | never |
|---|---|---|---|---|
| Shop 5. Cart total ignores quantity | 0 | 0 | 3 | 0 |
| Shop 6. Invalid email at checkout | 0 | 0 | 3 | 0 |
| Shop 7. Discount twice | 0 | 0 | 3 | 0 |
| Shop 8. Save changes does nothing | 2 | 0 | 0 | 1 |
| Shop 9. $NaN | 0 | 0 | 3 | 0 |
| Shop 10. Long name on mobile | 0 | 0 | 0 | 3 |
| Shop 11. Session after logout + reload | 0 | 0 | 2 | 1 |
| Shop 12. Wrong-password error placement | 0 | 0 | 0 | 3 |
| Shop 13. Wrong order opened | 0 | 0 | 3 | 0 |
| Holdout 3. One night charged | 0 | 0 | 2 | 0 |
| Holdout 4. Check-out before check-in | 0 | 0 | 2 | 0 |
| Holdout 5. Double-click Book now | 0 | 0 | 2 | 0 |
| Holdout 6. Room name on mobile | 0 | 0 | 1 | 1 |

Same pattern as (c), slightly lower: Gemma reached the cart, checkout, orders and the booking
form in every run, filed nothing itself, tried no double click or reload, and flagged a few
steps; Opus confirmed what it was shown (bug 8 twice, and on the holdout "the booking form accepts
dates in the past" twice: real, unplanted behaviour, hence holdout precision 80%). The strongest
reviewer measured can't find what the explorer doesn't put in front of it.

## Run 6: all four setups side by side

Per judgement bug: found in N of the buggy runs (shop 3, holdout 2). R = reached but not found,
— = never reached in any run. Small samples: 3 shop runs and 2 holdout runs per setup.

| Bug | a) Haiku | b) Sonnet | c) Gemma + Sonnet rev. | d) Gemma + Opus rev. | run 3 Sonnet alias (f6151b32) |
|---|---|---|---|---|---|
| Shop 5. Cart total ignores quantity | 0 (R) | **2** | 0 (R) | 0 (R) | 1 |
| Shop 6. Invalid email at checkout | 0 (R) | 0 (R) | 0 (R) | 0 (R) | 1 |
| Shop 7. Discount twice | 0 (R) | 1 | 0 (R) | 0 (R) | 1 |
| Shop 8. Save changes does nothing | 1 | 0 (R) | **2** | **2** | 1 |
| Shop 9. $NaN | **3** | **3** | 1 | 0 (R) | 3 |
| Shop 10. Long name on mobile | 0 — | 0 (R) | 0 — | 0 — | 1 |
| Shop 11. Session after logout + reload | 0 (R) | 0 (R) | 0 (R) | 0 (R) | 0 |
| Shop 12. Wrong-password error placement | 0 — | 0 (R) | 0 — | 0 — | 1 |
| Shop 13. Wrong order opened | **3** | **3** | 0 (R) | 0 (R) | not planted yet |
| Holdout 3. One night charged | **2** | **2** | 0 (R) | 0 (R) | 1 |
| Holdout 4. Check-out before check-in | 0 (R) | **2** | 0 (R) | 0 (R) | 1 |
| Holdout 5. Double-click Book now | **2** | 0 (R) | 0 (R) | 0 (R) | 0 |
| Holdout 6. Room name on mobile | 1 | **2** | 0 — | 0 (R) | 0 |
| **AI-only, shop / holdout** | 26% / **62%** | **33% / 75%** | 11% / 0% | 7% / 0% | 38% / 25% |

**What each setup's misses have in common.**
- **Haiku:** coverage. Its shop misses are mostly pages it never got to in 40 steps (cart,
  checkout, login, the long-name product), while it spent steps on lists, profile and orders. Where
  it arrives it uses the charter's techniques (double click, reload, phone width), which is why it
  finds the holdout's double booking that Sonnet missed.
- **Sonnet:** recognition and triggering on pages it did reach (the profile save, the mobile
  overflow on the shop, the double-click booking). Its "false alarms" are real behaviour of the
  clean builds (quantity 0, recent orders differing from My orders, dates outside availability).
- **Gemma + a Claude reviewer:** the explorer. Gemma reaches nearly every bug's page (the "R"s)
  but files nothing and rarely tries a technique; the reviewer only sees the few steps Gemma flags
  (1–4 a run), so Sonnet or Opus there adds 0–2 bug-runs. A stronger reviewer (Opus) did no better
  than Sonnet, and the local qwen3:14b (run 5, 19% shop) did better than both, because Gemma
  flagged the order step that time. The reviewer's ceiling is set by what the explorer flags.
- **Every setup:** bug 11 (log out, then reload) and bug 6 (an invalid email at checkout) were
  found by no setup in run 6: the first needs a two-step sequence nobody chose in 40 steps, the
  second an invalid value typed on a page most runs reached late or not at all.

## Run 7, M2: Haiku 5.5 on benchmark v2 (the baseline)

Result `e92d2c6b` (commit 3276fab), `claude-haiku-5-5`, benchmark **v2** (the four unplanted
behaviours fixed, D93), judge ollama/gemma4:12b, 480 s and 40 steps, holdout first. No usage
limit. $0.72 estimated for the 7 runs. Runs: holdout 004ae115, 4d761dd0, clean c0cd6ae3; shop
9288c7a3, 5989e6a9, 04a98fc6, clean dc157d67.

| Bug | found | dropped | reached | never |
|---|---|---|---|---|
| Shop 5. Cart total ignores quantity | 0 | **3** | 0 | 0 |
| Shop 6. Invalid email at checkout | 0 | 0 | 0 | 3 |
| Shop 7. Discount twice | 1 | 0 | 2 | 0 |
| Shop 8. Save changes does nothing | 3 | 0 | 0 | 0 |
| Shop 9. $NaN | 2 | 0 | 1 | 0 |
| Shop 10. Long name on mobile | 0 | 0 | 0 | 3 |
| Shop 11. Session after logout + reload | 0 | 0 | 3 | 0 |
| Shop 12. Wrong-password error placement | 0 | 0 | 0 | 3 |
| Shop 13. Wrong order opened | 3 | 0 | 0 | 0 |
| Holdout 3. One night charged | 2 | 0 | 0 | 0 |
| Holdout 4. Check-out before check-in | 2 | 0 | 0 | 0 |
| Holdout 5. Double-click Book now | 1 | 0 | 1 | 0 |
| Holdout 6. Room name on mobile | 1 | 0 | 1 | 0 |

Against run 6's Haiku (v1, `091936b3`): shop 26% → 33%, holdout 62% → 75%; no run ended early
(the early-finish correction, D92, had nothing to correct this time). Clean-shop false alarms
2.0: "quantity 0 is added as 1" (the owner's open product question) and "a long special-character
search closes the search panel with no message" (new; real behaviour of the clean build).

**Bug 5 was lost to my own guard (D96).** Haiku found it in all 3 shop runs (quantity 2, line
$24.00, total $12.00); replay dismissed all three, seeing quantity 1. The agent had clicked "Add
to cart" twice, seconds apart; replay repeats steps back to back and M1's 500 ms double-click
guard swallowed the second click. With the guard keyed on the click's `detail` instead, the shop
would have read 12 of 27 (44%) if replay had confirmed them, as it did in run 6. The holdout is
unaffected.

**Misses:** checkout (bug 6), the long-name product (10) and the login page (12) never reached
in 40 steps; logout + reload (11) reached in all 3 runs but never the two-step sequence.

## Run 7, M4: critical flows on the shop (Haiku 5.5)

`scripts/flows_measure.py`: a fresh workspace, the shop as a target with three journeys (sign in;
add to cart and check out; change profile: plain product journeys, `flows.DEMO_SHOP_FLOWS`), two
runs (480 s, 40 steps). Run 1 learns, run 2 replays. Judge-free: no benchmark scoring.

**First version (commit 8263e2c).** Run 1: 3 journeys covered in 34 model calls ($0.093);
sign in passed, "add to cart and check out" FAILED because, after the order was placed, the agent
opened an order and saw planted bug 13 (the checkout itself worked), "change profile" failed
(planted bug 8). Run 2: the two failing journeys were rechecked by replay with no model, but sign
in's replay didn't match and the agent, re-doing it, failed it for planted bug 2 (the profile's
orders don't load). Two flaws: a journey's verdict absorbed bugs that don't stop the journey, and
a failure's checks mixed what the agent saw (an order number that changes every run) with what it
expected.

**Fixed (e49bce8):** a bug that doesn't stop the journey is reported and the journey passes;
on FAILED only quotes after "expected" become checks; a check matches whatever its numbers are.

**Second measurement (commit a6b4a22).** Run 1: 36 model calls ($0.083): sign in passed,
checkout passed, change profile failed with `expected "Profile saved"`. Run 2: **0 model calls
for the journeys**: both passing journeys replayed with every check passing, and the profile
journey's failing script replayed and found bug 8 again, confirmed by the replay itself. The
whole run cost about the same ($0.10), but run 2's 40 steps all went to exploration, where run
1 had about 4 left after learning the journeys.

**What it shows.** Journeys are learned once (≈12 model calls each) and then checked for the
price of a browser; a known failure stays found without the model; a learning run spends most of
its step budget on the journeys (a team adding flows should expect the first run to explore
less). Two samples per version: small, as everything in this file.

## Run 7, M6: Haiku 5.5 on benchmark v2 with the shop's critical flows

Result `2f9e0744` (commit 8aa5746), `claude-haiku-5-5`, benchmark v2, `bench --flows` (the shop
target has the three journeys; specs off: not measured yet, D97), judge ollama/gemma4:12b, 480 s
and 40 steps, holdout first. No usage limit; $0.72 for the 7 runs. Runs: holdout e4a102b1,
181f43eb, clean e03c0ac0; shop 64d886d0, edbe935e, c93c162d, clean 9b353008.

| Set | AI-only | All | Precision | False alarms | vs M2 (no flows) |
|---|---|---|---|---|---|
| Shop | 30% (8 of 27) | 51% (20 of 39) | 89% | 1.0 | 33% (9 of 27)*, 100%, 2.0 |
| Holdout (no flows) | 62% (5 of 8) | 75% (9 of 12) | 93% | 1.0 | 75% (6 of 8), 93%, 0.0 |

\* M2's shop lost bug 5 three times to the double-click guard (D96); here bug 5 was found once.

The holdout has no flows, so its difference from M2 (one bug-run: the mobile room name, and one
clean-build report, "the booking dates break across lines on a phone") is run-to-run variation
over two runs, not a change.

**The journeys inside the benchmark (shop, signed in with a saved login setup):**

| Run | Sign in | Add to cart and check out | Change profile | Journey model calls |
|---|---|---|---|---|
| 1 (learn) | passed (7) | passed (15) | failed: expected "Profile saved" (11) | 33 |
| 2 | failed (10): the demo credentials showed as "[test account] / [secret]" | repaired (9): the replay ran but "Order confirmed" wasn't on the page | still failing, by replay (0) | 19 |
| 3 | still failing, by replay (0) | repaired (10): a check from run 2 quoted earlier pages ("Go to checkout") | still failing, by replay (0) | 10 |

Two flaws in my flows code that M4 (a workspace without a login setup) didn't show:
- **A sign-in journey on a target that has a saved login.** The worker hides the saved
  credentials from the model (`[test account]`, `[secret]`), and the login page shows the demo
  account, so the journey's agent saw placeholders, couldn't sign in, and filed "Critical flow
  failed: Sign in": a false finding (shop precision 89%).
- **Checks the final page can't show.** A PASSED summary can quote texts from earlier pages of
  the journey; saved as checks, they fail every replay and force a repair.
Both are fixed after this benchmark (so Sonnet in M6 runs on the same code as this result):
a check is kept only if it is on the episode's final page, and a journey's task says when the
run is already signed in with hidden credentials (D98).

**Flows' own finding:** "Change profile" (planted bug 8) was found in all 3 shop runs, twice by
replay with no model call.

## Run 7, M6: Sonnet 5.5 on benchmark v2 with the shop's critical flows

Result `5e64c8fc` (commit dde46e0: the same code as the Haiku row `2f9e0744`), `claude-sonnet-5-5`
(cheap calls `claude-haiku-5-5`), `bench --flows` with the journeys' scripts kept from the Haiku
benchmark, judge ollama/gemma4:12b, 480 s and 40 steps, holdout first. No usage limit; $10.63 for
the 7 runs (cap $15). Runs: holdout 95ffc528, 84da4309, clean 3db8703e; shop 8e1afa9c, e9cef00a,
82896fd7, clean 3ea8dda3.

| Bug | Haiku M6 (found / runs) | Sonnet M6 |
|---|---|---|
| Shop 5. Cart total ignores quantity | 1 / 3 | 2 / 3 |
| Shop 6. Invalid email at checkout | 0 | 0 (never reached) |
| Shop 7. Discount twice | 0 | 2 / 3 |
| Shop 8. Save changes does nothing | 3 / 3 | 3 / 3 |
| Shop 9. $NaN | 1 / 3 | 3 / 3 |
| Shop 10. Long name on mobile | 0 | 0 (reached twice) |
| Shop 11. Session after logout + reload | 0 | 0 (reached, never the sequence) |
| Shop 12. Wrong-password error placement | 0 | 0 (never reached) |
| Shop 13. Wrong order opened | 3 / 3 | 3 / 3 |
| Holdout 3. One night charged | 2 / 2 | 0 (reached twice) |
| Holdout 4. Check-out before check-in | 2 / 2 | 2 / 2 |
| Holdout 5. Double-click Book now | 1 / 2 | 2 / 2 |
| Holdout 6. Room name on mobile | 0 | 0 (reached twice) |
| **AI-only, shop / holdout** | 30% / 62% | **48%** / 50% |

**The journeys:** all three replayed with no model call in every shop run (Haiku had learned and
repaired them). Checkout passed by replay 3/3; "Change profile" was re-found failing (bug 8) by
replay 3/3. "Sign in" was also "still failing" by replay 3/3: the false failure Haiku's run saved
(D98's first flaw) kept being re-found. **A failing script is never rechecked by the agent**, so a
wrong failure sticks until someone edits the journey: the next fix (recheck a failing journey with
the agent every few runs) is in "Needs me".

**What separates the models.** On the shop Sonnet triggers more (double clicks on the discount,
2/3; the $NaN price every run) and reports the cart total twice; on the holdout it missed the
one-night total that Haiku found 2/2, and found the double booking 2/2. Two holdout runs per model
move the number by 12 points per bug-run: the holdout difference is inside the noise. Sonnet costs
~16× Haiku per run ($1.65 against $0.105 on the shop), as in run 6.

**Clean-build reports (2.0 on the shop):** "quantity 0 is added as 1" and "the cart is emptied
by a reload": both the owner's open product questions, real behaviour of the clean build.

## Run 8, N1: Haiku 5.5 through the real Claude API (benchmark v2)

Result `6dc913ac` (commit b5aaf9b), `claude-haiku-5-5`, provider **claude (API)**, judge
ollama/gemma4:12b, 480 s and 40 steps, holdout first, no flows. $0.111 charged for the 7 runs
(**$0.016 per run**). Runs took 118–164 s (the CLI: ~275 s), all 40 steps used.

| Bug (judgement only) | API (6dc913ac) | claude-cli baseline (run 7, e92d2c6b) |
|---|---|---|
| Shop 5. Cart total ignores quantity | 1/3 | 0/3 (lost to D96's guard) |
| Shop 7. Discount twice | 2/3 | 1/3 |
| Shop 8. Save changes does nothing | 1/3 | 3/3 |
| Shop 9. $NaN | 3/3 | 2/3 |
| Shop 13. Wrong order opened | 2/3 | 3/3 |
| Shop 6, 10, 11, 12 | 0 | 0 |
| Holdout 3. One night charged | 2/2 | 2/2 |
| Holdout 4. Check-out before check-in | 0/2 | 2/2 |
| Holdout 5. Double-click Book now | 2/2 | 1/2 |
| Holdout 6. Room name on mobile | 1/2 | 1/2 |

Same totals as the CLI baseline on the shop (9 of 27), one fewer on the holdout (5 of 8): the
same model behaves the same through either path, within noise (the 95% intervals overlap almost
entirely, N3). One report on the clean holdout was confirmed by replay: "Double-clicking Book now
creates two identical bookings". The clean build ignores the second click of a double click
(D93), so this was most likely two separate clicks seconds apart (two real bookings), which
replay also repeats. A precision cost of the double-click technique, not a planted bug.

## Run 8, N2: the flow fixes (D98) and the failing-journey recheck (Haiku, claude-cli)

Result `6c7257ae` (commit 626f25c), `bench --holdout-first --flows --runs 4` (D101). Shop AI-only
39% (14 of 36), holdout 75% (6 of 8). Per bug, shop: 7 found 3/4, 8 4/4, 9 3/4, 13 4/4; 5, 6, 10,
11, 12 never. Holdout: 3, 4, 5 2/2, 6 0/2.

| Run | Sign in | Add to cart and check out | Change profile (planted bug 8) |
|---|---|---|---|
| 1 (391a69ad) | passed, 3 calls | passed, 12 calls (learned) | failed, 12 calls (failure saved) |
| 2 (89f1b3b3) | passed, 1 call | **replayed, 0 calls** | still failing by replay, 0 calls |
| 3 (c6685a83) | passed, 4 calls | **replayed, 0 calls** | still failing by replay, 0 calls |
| 4 (8c8ae856) | **replayed, 0 calls** | **replayed, 0 calls** | **rechecked by the agent**, 9 calls: still fails |

- **D98 fix 1 works:** "Sign in" never failed on a signed-in run. In runs 1–3 the agent passed it
  by checking the signed-in state; a check with no action saves no script, so it was re-checked
  (1–4 calls) until a run's episode left a replayable step.
- **D98 fix 2 works:** checkout's checks were all on its final page, so its replay passed in
  every later run (run 7's version re-learned it every run).
- **The recheck works as designed:** the known failure cost no model call in runs 2 and 3 and
  went back to the agent in run 4, which confirmed it (a real bug, so it stays found).
- Clean shop, 3 confirmed reports, all real behaviour of the clean build: quantity 0 is added
  (the owner's open question since run 4), a reload empties the cart (open since run 3), a long
  search hides the search box (first seen in run 7).

## Run 8, N3: Haiku 5.5, 8 runs per app (benchmark v2, claude-cli)

Results `d304f3ce` and `7a05a19d` (both commit 447c7fc, identical settings: 480 s, 40 steps, no
flows, holdout first, judge ollama/gemma4:12b; 4 buggy + 1 clean run per app each). No usage
limit; est. $0.10 per run.

| Bug (judgement only) | Found in 8 runs | Note |
|---|---|---|
| Shop 5. Cart total ignores quantity | 7 | with D96's fix, replay keeps it |
| Shop 6. Invalid email at checkout | 1 | checkout is rarely reached with a valid cart in 40 steps |
| Shop 7. Discount twice | 2 | needs a double click on Apply with a code |
| Shop 8. Save changes does nothing | 4 | |
| Shop 9. $NaN | 7 | |
| Shop 10. Long name on mobile | 0 | the product with the long name is rarely opened at phone width |
| Shop 11. Session after logout + reload | 0 | the benchmark runs signed in with a saved login; logout is denied |
| Shop 12. Wrong-password error placement | 0 | a signed-in run rarely goes back to the login page to try a wrong password |
| Shop 13. Wrong order opened | 8 | |
| Holdout 3. One night charged | 7 | |
| Holdout 4. Check-out before check-in | 5 | |
| Holdout 5. Double-click Book now | 8 | |
| Holdout 6. Room name on mobile | 0 | found 1–2 times in earlier runs; a layout check at phone width |

Pooled: shop 40% (29 of 72; Wilson 30–52%), holdout 62% (20 of 32; Wilson 45–77%). Bug 11 can't be triggered on a signed-in run (logout is denied, run 4) and bug 12 rarely is;
without those two the shop is 29 of 56 (52%). The clean shop's reports (3 in part A, 1 in part B) are the same real
behaviours as N2: a reload empties the cart, quantity 0 is added, a search hides the search box.

## Run 8, N4: real-world v1, Haiku 5.5 on IT-Tools (claude-cli)

Commit 447c7fc, 480 s, 40 steps, judge ollama/gemma4:12b, start on the feature's page. 10 runs;
a usage limit stopped the rest. Every miss, read from the saved steps:

| Bug | Runs | Why it was missed |
|---|---|---|
| IT-1 `IVX`/`IIII` accepted | 3 | Run 1 typed `IIII`, got `4`, wrote that it "should be rejected or flagged", and didn't report it. Runs 2–3 only tried non-Roman letters (`ABC` → `NaN`), which all three reported: same root cause and fix, judged a different bug. |
| IT-2 IPv4 input read-only | 3 | The read-only field made Playwright's fill time out. Two runs hit it (one six times) and blamed their tool; one never reached the real field (stale element ids). |
| IT-4 favorite button | 3 | Never clicked the heart; explored token options and mobile layout. |
| IT-5 lower-case secret | 1 | Typed a lower-case secret, saw "Secret should be a base32 string", and trusted the app: reported that codes still show for an "invalid" secret. |

Patterns: **reached but not reported** (4 of 10 runs) is the main loss, not exploration. Two
fixes are cheap and general: turn a fill timeout on a visible input into "this input did not
accept typing", and act on the agent's own "should be rejected" reasoning after an `ok`. The
third (IT-5) needs domain knowledge (base32 is case-insensitive): a bigger model or a spec.

**The other 8 runs (same afternoon, on the owner's go-ahead):** IT-5 ×2 reached the bug and read
it the same wrong way as run 1. RA-1 ×3 never opened "Add filter → Remove all filters"; RA-2 ×3
never opened an order from page 2. On react-admin every run typed injection-style text into the
orders search first, which left the list filtered, then reported tabs and paging "doing nothing".
Final: 0 of 18 found, 6 reached (IT-Tools), 12 never. React-admin's data is regenerated on every
page load, so most of its reports couldn't be replayed.
