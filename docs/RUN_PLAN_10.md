# Run 10, step 6: passive API checks (ROADMAP item 10)

**Goal:** many bugs show in an app's own API traffic before they show on the screen. A UI run
already sees every request the app makes; checking them costs no extra steps and no model calls.
This adds those checks to **both engines** (the loop and deep mode) and the crawl, as
deterministic findings, plus one model-facing view for what only judgement can catch.

## What is observed
One capture layer in `browser.listen` (used by the crawl, the loop and deep mode), so the three
see the same thing. For every request the page makes that is **same-site with the page** and of
type `fetch`, `xhr` or `document`, an `ApiCall` is kept per page: method, URL, status, duration
(Playwright's request timing, request start to response end), content type, and the problems
found in its body. **Bodies are never stored**: they are read once (text-like types, at most
256 KB), scanned, and dropped; only the matched snippet is kept, redacted. Third-party calls are
left to the existing failed-request check (a slow analytics script isn't the app's API).

## What counts as a finding (deterministic, confirmed from the start)
| Check | Finding | Severity | Why this rule |
|---|---|---|---|
| 5xx responses | unchanged: the existing "GET /api/x fails with HTTP 500" | high | already reported; not reported twice |
| 4xx on the app's own API | unchanged, **except a 401 on a fetch/xhr when the run isn't signed in** | high (data) / medium | an anonymous visitor's 401 on `/api/me` is how most apps say "not logged in"; the owner's rule. A 401 while signed in still counts (a session that broke) |
| Slow responses | "Slow API: GET /api/orders takes 4.2 s" | low | **3 s, seen on two or more calls to the same endpoint, or 10 s once.** 3 s is the line the slow-page check already uses (SLOW_PAGE_MS) and where users start to leave; 10 s is Nielsen's limit of attention. Two calls, because one slow call is often the network, not the app. Endpoints are compared with ids folded (`/api/orders/194` and `/195` are one) |
| Error or stack-trace bodies | "API response exposes a stack trace: GET /api/x" | medium (security: information disclosure, CWE-209) | a body with a Python traceback, a JS/Java/.NET stack, a PHP fatal error, or a raw SQL error (SQLSTATE, ORA-, PG::, SequelizeDatabaseError). Any status: a 200 with a stack trace leaks too |
| Sensitive data in responses | "API response contains a password hash: GET /api/users" | high (security) | only formats that are never legitimate in a browser response: password fields with a value, bcrypt/argon2/scrypt hashes, private keys, AWS access keys, Stripe/GitHub/Slack **secret** tokens. **Not** JWTs or session tokens (a login response returns one by design) |
| Other users' data | "API response lists 12 email addresses while signed out" | medium | **five or more distinct email addresses in one same-site response while the run isn't signed in**. Signed-in runs are skipped: an admin's customer list is supposed to show emails |
| CORS failures | "Cross-origin request blocked by CORS: https://api.example.com" | high for fetch/xhr | one finding per blocked origin. The console error and the failed request it causes are folded into it (today one CORS problem comes back as two or three findings) |
| Response contradicts the UI | **not a finding**: a candidate for the model | — | see below |

Every check groups by problem across pages, as console errors and failed requests already do
(D14): the same endpoint on ten pages is one finding listing ten pages.

## The model-facing part (both engines)
Whether "the API said `total: 24` and the page shows `$12`" is a bug needs judgement (formats,
rounding, a field that isn't shown on purpose). So it isn't a deterministic finding:
- **Deep mode:** a new read-only tool, `api_calls`, lists the same-site API calls since a mark
  (method, path, status, duration, and a short excerpt of a JSON body's scalar fields), and the
  checklist's "network" area asks to compare what the API returned with what the page shows.
- **The loop:** the observation after a step lists the same-site API calls that step caused, with
  the same short JSON excerpt, next to the console and network lines it already shows.
In both, a report the model makes from it goes through verification like any other.

## False-alarm risks, and how they're measured
- A login form, `/api/me` or a session check answering 401 while signed out: excluded by rule.
- Slow third-party or long-running export endpoints: same-site only; two calls or 10 s.
- Error words in legitimate content (a blog post about stack traces): the patterns need the shape
  of a real trace (file and line, "at x (file:line:col)", a SQLSTATE code), not a word.
- Public pages that list staff emails: the email rule needs five or more distinct addresses and a
  signed-out run; it's medium, not high.
- **Measured** on the clean shop and the clean holdout: the crawl (`worker scan`) and one loop run
  (Haiku, owner's login) on each clean build after the checks land, then the model-facing part the
  same way. **A check that adds a false alarm there is fixed or dropped.** The buggy builds must
  still report shop bug 2 and holdout bug 1 exactly once each.

## PRs (stacked on run 10's evaluation PR)
1. `api-capture`: this plan, `ApiCall`, the capture in `browser.listen`, filed per page by the
   crawl, the loop and deep mode. No findings yet.
2. `api-findings`: the deterministic checks above, the 401 rule, CORS grouping; false alarms
   measured on both clean builds.
3. `api-to-model`: deep mode's `api_calls` tool and checklist line, the loop's observation line;
   measured again.

## Measured (PR 2, 2026-12-06)
| Build | Crawl (`worker scan`, $0): findings before → with the API checks | One loop run, Haiku 5.5 (owner's login): findings from the API checks |
|---|---|---|
| Clean shop (5174) | 0 → **0** | **0** (its 2 reports are the model's own: B6, deliberate; "Save sends no request", demo behaviour like B4) |
| Clean holdout (5176) | 1 → **1** (the known metadata finding) | **0** (only the metadata finding) |
| Buggy shop (5173) | 7 → 7; bug 2 once ("GET /api/profile fails with HTTP 500") | not run |
| Buggy holdout (5175) | 5 → **3**: bug 1 was three findings (`?room=1`, `2`, `3`), now one ("GET /api/availability fails with HTTP 503") | not run |

**No check added a false alarm on either clean build**, so none is dropped. The demo apps make few
API calls (`/api/profile`, `/api/availability`), so this shows the checks stay quiet on clean
traffic; it doesn't show how often they fire on real apps. The unit tests cover every rule's
positive and negative cases.

## Measured (PR 3, 2026-12-06)
The model now sees the API's answers. One run per clean build (owner's login, $0 charged):

| Run | API answers the model saw | Reports from them | All reports |
|---|---|---|---|
| Loop, Haiku 5.5, clean shop (`cfa2e939`) | 6 "APP'S API ANSWERS" lines (`/api/profile`) | 0 | 1, dismissed by verification (the demo's "Save" sends no request, as B4) |
| Loop, Haiku 5.5, clean holdout (`08c9381e`) | 4 lines (`/api/availability`) | 0 | the known metadata finding |
| Deep mode, Sonnet 5.5, clean holdout (`6d8b12b6`) | 2 `api_responses` calls | 0 | the holdout's real defects already reviewed (H1–H6 in `docs/DEEP_REVIEW_RUN10.md`) |

**No false alarm from the API view.** The demo apps' answers agree with their pages, so this shows
the view doesn't make the model invent contradictions; it can't show yet that it finds real ones
(none is planted). Development mode fetches some endpoints twice (React's strict mode), so the
loop sometimes sees the same line twice.
