# Walkthrough

A study guide, one section per component: what it does, how it works, why it's built this way,
weak spots, and three interview questions with good answers.

**How to read it:** the first part (up to "Benchmark") describes the core as it is today, last
checked against the code on 2026-12-30. The sections named after a run ("Run 2: …" and later)
explain what that run added and how things stood then; where a later run changed something, the
later section wins.

---

## Report models (`apps/worker/src/worker/report.py`)

**What:** Pydantic models for the checker's output: `Report` → `PageResult` → console errors,
failed requests, accessibility violations; plus `BrokenLink`.

**How:** each class is a typed schema. `model_dump_json()` writes JSON, `model_validate_json()`
reads it back and *validates* it: wrong types or unknown enum values raise `ValidationError`.
`schema_version` marks the format so readers can handle old files.

**Why:** the worker and the web app are different languages. One typed definition, validated
at the boundary, stops them from silently disagreeing about the data.

**Weak spots:** the TypeScript copy in the web app is written by hand; a drift test compares it
with the exported schema, so forgetting it fails CI. No migration logic yet for future schema versions.

**Interview Q&A**
1. *Why Pydantic instead of plain dicts?* Dicts accept anything; a typo in a key or a string
   where a number belongs only fails later, far from the cause. Pydantic fails at the boundary
   with a clear message, and the class doubles as documentation.
2. *Why `Field(default_factory=list)`?* Each object gets its own new list. A shared mutable
   default is a classic Python bug; Pydantic happens to copy defaults, but the factory states
   the intent explicitly.
3. *What is `schema_version` for?* When the format changes incompatibly, readers can tell old
   files from new ones and handle or reject them, instead of misreading them.

---

## URL helpers (`apps/worker/src/worker/urls.py`)

**What:** `normalize(url)` returns one canonical string per page; `is_same_origin(url, start)`
keeps the crawl on the target site.

**How:** `urlsplit` breaks a URL into parts. Normalization drops the `#fragment`, lowercases
scheme and host, drops default ports (80/443), turns an empty path into `/`. Origin = (scheme,
host, port), with the default port filled in; only http(s) qualifies. Query parameters are sorted
(`?b=1&a=2` is `?a=2&b=1`). `is_same_site` also accepts the https version of an http target.

**Why:** the crawler's visited set compares strings. Without normalization, `/cart` and
`/cart#top` look like two pages and loops become possible.

**Weak spots:** `/` and `/index.html` still count as different pages. Path case is kept on purpose.

**Interview Q&A**
1. *Why drop the fragment?* The browser never sends it to the server; it's the same document.
2. *Why not lowercase the whole URL?* Scheme and host are case-insensitive by spec, but the
   path and query may not be: `/Cart` and `/cart` can be different pages.
3. *What counts as "same origin"?* Same scheme, host and port: the browser's own security
   boundary. `http://site` and `https://site` are different origins.

---

## Crawler (`apps/worker/src/worker/crawler.py`)

**What:** visits every same-origin page reachable from the start URL, each exactly once, up to
`max_pages` (30) and `max_depth` (5 links from the start).

**How:** breadth-first search. A queue of `(url, found_on, depth)`, a `seen` set of normalized
URLs (added when *queued*, not when visited), and a page budget. The page-visiting function is
passed in as a parameter.

**Why:** BFS covers the pages closest to the start first, so a cut-off crawl still covers the
most reachable pages. Passing `visit` in (dependency injection) lets the loop logic be tested
in milliseconds with a fake site, without a browser.

**Weak spots:** visits pages one at a time (no parallelism).
`found_on` keeps only the first page that linked to a URL.

**Interview Q&A**
1. *How do you stop a crawler from looping forever?* A visited set of normalized URLs stops
   revisits; a page budget stops infinite URL spaces like `?page=1,2,3…` that a set can't.
2. *Why add to `seen` when queuing rather than when visiting?* Otherwise two pages linking to
   the same URL would queue it twice before either visit happens.
3. *Why BFS rather than DFS?* With a page budget, DFS can spend the whole budget down one deep
   path; BFS spreads coverage across the site's top levels first.

---

## Page visits (`apps/worker/src/worker/browser.py`)

**What:** `visit_page(context, url)` loads one URL in headless Chromium and returns a
`PageResult` (status, title) plus the absolute URLs of all links on the page.

**How:** a fresh tab per URL inside a shared browser context. `page.goto` with a 15 s timeout;
then wait for `networkidle` (no requests for 500 ms), giving up quietly after 5 s; then read
every `a.href` via JavaScript. Navigation errors become `PageResult.error`, not exceptions.

**Why:** React renders links after the `load` event, so waiting for the network to go quiet
finds them. Fresh tabs keep each page's events separate; the shared context keeps cookies.
Errors-as-data means one dead page doesn't kill the whole run.

**Weak spots:** `networkidle` can be slow on chatty pages (polling) and fast-but-premature on
apps that render after a timer. `a[href]` misses navigation done by buttons or JS handlers.

**Interview Q&A**
1. *Why wait for `networkidle`?* SPAs build the DOM with JavaScript after load; reading links
   too early misses them. The timeout stops pages that never go quiet from hanging the run.
2. *Why a new page per URL?* Event listeners (console, network) attach per page, so late events
   from one page can't be blamed on the next.
3. *How are test pages served?* A pytest fixture starts Python's `http.server` on port 0 (the
   OS picks a free port) in a background thread: real HTTP, no mocks, no port clashes.

---

## Demo shop (`apps/demo`)

**What:** the benchmark target. A small React shop (product list, product page, cart,
checkout, login, profile, orders, shipping, returns, stores) with 22 planted bugs listed in
`bugs.json` (9 need judgement, 13 are for the free checks; bug 13 sits behind the login), plus a
prompt-injection review on the Linen Notebook page. Two builds from one codebase: buggy on
5173, clean on 5174.

**How:** `src/bugs.ts` exports `bug(n)`, true except in Vite's `clean` mode. Each bug is a
one-line branch, e.g. `cartTotal(cart, { ignoreQuantity: bug(5) })`. A tiny Vite plugin
returns real HTTP errors (500 for `/api/profile`, 404 for `/return-policy`).
`verify/bugs.e2e.ts` proves each bug on both builds: present on `buggy`, absent on `clean`. Run `npm run verify-bugs`.

**Why:** a benchmark needs ground truth. The buggy build measures recall (how many planted bugs
the agent finds); the clean build measures false alarms (anything reported there is wrong).
Using one codebase means the only difference between the two is the bugs.

**Weak spots:** nine judgement bugs is a small sample, so one found or missed bug moves AI-only
recall by 11 points. Bugs 14–22 were each planted together with the check that finds them, so they
prove the checks work, not that the product finds unknown bugs. The bugs are known to whoever
writes the agent prompt; the holdout app and the real-world benchmark are the fairer tests, though
the holdout has the same author. The cart lives in memory, so a full page load
empties it.

**Interview Q&A**
1. *How do you measure false alarms?* Run the agent against the clean build, which is the same
   code with every bug switched off. Anything it reports there is a false alarm by definition.
2. *Why verify the planted bugs with tests?* So the ground truth is itself proven: if a refactor
   accidentally removed a bug, the benchmark would quietly report a "miss" that isn't the
   agent's fault. The check also proves each bug disappears in the clean build.
3. *Why does the 404 need a server plugin?* A single-page app's dev server returns `index.html`
   with status 200 for any path; the "not found" page is drawn by JavaScript. To give the
   checker a real HTTP 404, the server has to send one.

---

## Database schema (`apps/web/prisma/schema.prisma`) and its Python mirror (`apps/worker/src/worker/db/models.py`)

**What:** 25 tables and seven enums (`docs/DATABASE.md` explains each one). Prisma owns the schema and migrations; the worker describes the same tables with
SQLAlchemy.

**How:** `prisma migrate dev` turns schema changes into SQL migration files. The Python models
use `create_type=False` enums and `server_default`s, so they never try to create anything.
A test builds a fresh database from the migration SQL and compares it with the models.

**Why:** two languages share one database. One owner (Prisma) avoids two competing migration
systems; the drift test catches the mirror falling behind.

**Weak spots:** the mirror is still hand-written, so every schema change touches two files.
Money is stored as `Float` (fine for cost tracking at fractions of a cent; `Decimal` would be
the choice for billing).

**Interview Q&A**
1. *Why does Prisma own the schema when Python also writes to it?* One source of truth for
   migrations. The web app needs typed queries most; the worker only mirrors the tables and a
   test proves the mirror matches.
2. *Why do ids come from Postgres (`gen_random_uuid()`)?* Prisma's `uuid()` default runs in
   JavaScript. Rows inserted from Python would have no id. A database default works for every
   client.
3. *How do you catch schema drift?* The test database is built from the real migration SQL,
   then SQLAlchemy's inspector compares tables, columns and nullability with the models.

---

## Run queue (`apps/worker/src/worker/queue.py`, `runner.py`, `main.py`)

**What:** the web app inserts a `runs` row with status `queued`; the worker claims it, does the
work, and sets `done`, `failed` or `stopped`.

**How:** the database function `claim_next_run` does `SELECT ... WHERE status='queued' ORDER BY
created_at LIMIT 1 FOR UPDATE SKIP LOCKED`, sets `running` and starts the lease in one statement.
`transition()` only allows legal moves: queued→running/stopped, running→done/failed/stopped, and for
deep runs running→paused and paused→queued/stopped. `process_next` wraps the work in try/except, so any exception
becomes `failed` with the error text. `uv run worker` polls every second; `--once` does one run.

**Why:** Postgres is already there, and a row-lock queue is enough for this scale: no Redis, no
extra service to deploy. `SKIP LOCKED` lets many workers poll at once without blocking each
other or taking the same run.

**Crashed workers:** a running run is leased. Its worker renews `heartbeat_at` every 15 s, and any
live worker fails a run whose lease is older than 60 s ("Run 3: the queue under load, and leases").

**Weak spots:** a crashed run is failed, not retried, on purpose: it may already have clicked things.
Polling adds up to 1 s of latency (fix: Postgres `LISTEN/NOTIFY`).

**Interview Q&A**
1. *What does `SKIP LOCKED` do?* Rows locked by another transaction are skipped instead of
   waited for, so concurrent workers each get a different row immediately.
2. *Why commit right after claiming?* The status change to `running` is what keeps other
   workers away; committing makes it visible and releases the lock, so a long run doesn't hold
   a database transaction open.
3. *Why a transition table?* Status is the contract with the UI. Refusing illegal moves (like
   done → running) turns silent state bugs into loud errors.

---

## LLM clients (`apps/worker/src/worker/llm/`)

**What:** one interface, `LLMClient` (`decide` = pick one tool, `review_screenshot`,
`complete`), with five implementations: `ClaudeClient` (Anthropic SDK), `OllamaClient` (local
HTTP), `OpenAICompatClient` (any OpenAI-style endpoint), `ClaudeCliClient` (the owner's Claude login,
local testing only) and `FakeClient` (scripted, for tests). `make_client(settings)` picks by
`LLM_PROVIDER`. Deep mode doesn't use this interface: it drives Claude through the Agent SDK.
Every call returns a `Usage` with tokens and cost.

**How:** tools are described once as `ToolSpec` (name, description, JSON Schema) and converted
to each provider's format. Claude: `cache_control` on the last tool and on the system prompt
caches that prefix; `strict` tools; `tool_choice: auto`. Ollama: OpenAI-style function tools,
images as base64, and a fallback that finds a JSON tool call in plain text. Cost comes from a
price table (`pricing.py`); unknown models are charged the highest known price.

**Why:** swapping providers is a config change, so the benchmark can compare Claude and a free
local model on equal terms. FakeClient makes the agent loop testable for free and
deterministically.

**Weak spots:** prices are hard-coded and need updating by hand. The Ollama client uses one
model for both "agent" and "cheap" calls. The Claude client has run against the live API since run 8
($0.016 a Haiku run); its unit tests use a stand-in SDK object.

**Interview Q&A**
1. *Why an interface instead of calling the SDK directly?* The agent shouldn't care which model
   answers. It also lets every unit test use a scripted fake, so tests cost nothing and never
   flake on model randomness.
2. *How does prompt caching cut cost here?* Each step sends the same tools and system prompt
   followed by a new observation. Marking the end of the stable part as cacheable makes later
   steps read it at about a tenth of the input price.
3. *What if the model doesn't call a tool?* `decide` returns `tool_call=None`; the loop counts it
   as a wasted step against the budget and asks again, instead of crashing.

---

## Deterministic checks (`apps/worker/src/worker/browser.py`, `findings.py`)

**What:** for every page: console errors and uncaught exceptions, failed requests and HTTP
4xx/5xx (page, fetch/XHR, assets), broken links (including SPA "not found" pages), axe-core
WCAG A/AA and best-practice violations, slow loads (> 3 s), and a full-page screenshot.
`findings.py` turns them into bug reports. Later runs added layout and metadata checks, passive API
checks and the detectors for missed bug classes (their sections are below).

**How:** Playwright events (`console`, `pageerror`, `requestfailed`, `response`) fill lists
while the page loads. axe-core (vendored, pinned 4.14.0) is injected with `page.evaluate`, which
a site's Content Security Policy can't block. Findings are grouped by problem (same error text,
same failing URL, same axe rule), keep every page they were seen on, and carry the raw evidence.
Console warnings seen on exactly the same pages are one low finding titled by the warnings, not by
the pages (D130), so the crawl and a later run name it the same way: IT-4's missing translation,
logged on 49 pages, is one finding, not 49.

**Why:** these checks are free and never hallucinate, so they run first and on every page. Grouping
turns per-page noise into a report a developer can act on.

**Weak spots:** a broken link records only the first page that linked to it (the crawler's seen
set). The 3 s slow-page threshold is arbitrary, and local timings aren't representative. The
soft-404 heuristic (an h1 saying "not found") can miss custom wording.

**Interview Q&A**
1. *Why drop Chrome's "Failed to load resource" console errors?* They're Chrome's echo of a
   failed request that's already captured with better detail (URL, method, status). Keeping both
   would report the same bug twice.
2. *Why both WCAG A/AA and best-practice axe rules?* A/AA rules are testable requirements. The
   best-practice ones (landmarks, skip links, one main heading) were left out at first as advice
   (D14) and added later (D105) because a manual tester reports them; each is still one finding per
   rule, not one per page.
3. *How does it find broken links in a single-page app?* A real server 404 is caught by status
   code. An SPA returns 200 for every path, so a page whose main heading says "not found" counts too.

---

## Safety guard (`apps/worker/src/worker/safety/`)

**What:** rule 6.1 (no private/internal addresses, re-checked on every redirect, stay on the
target's origin), 6.2 (passive mode = links only), 6.6 (secrets redacted from logs and stored
text).

**How:** `NetworkGuard.vet(host, port)` resolves the name and requires every IP to be global
(`ipaddress.is_global`) and not a metadata endpoint, returning the IP to use. `GuardProxy` is
an HTTP/CONNECT proxy the browser must use; it calls `vet` per request and connects to the
returned IP. In dev mode only our demo shop ports on localhost are exempt. `check_mode` refuses
type/select/submit and non-link clicks in passive mode. Read-only mode (D139) refuses every
request that sends data, in the browser itself. `redact` masks API keys, bearer tokens
and `password=`-style values; a logging filter applies it to every log line.

**Why:** the worker's browser runs inside our infrastructure, so a user-supplied URL must never
reach internal services (SSRF). Enforcing in code, not in the prompt, means a confused or
manipulated model can't get around it.

**Weak spots:** the proxy forwards plain HTTP one request per connection (simple but slower). In
production I'd run a hardened egress proxy (e.g. Stripe's smokescreen) and firewall the worker's
network as a second layer.

**Interview Q&A**
1. *What is SSRF and why does a testing tool care?* Server-side request forgery: tricking a
   server into fetching URLs for you. Our worker fetches arbitrary URLs by design, so without a
   guard a user could read `169.254.169.254` (cloud credentials) or internal admin pages.
2. *Why a proxy instead of Playwright's `route`?* A test proved `route` only sees the first
   request; redirects are followed internally. A proxy sees every hop, and connecting to the
   vetted IP also defeats DNS rebinding.
3. *Why is the localhost exemption tied to specific ports?* So dev mode can test our own demo
   shops without opening Postgres, the web app or anything else on the machine.

---

## Passive scan and run execution (`scan.py`, `review.py`, `execute.py`, `storage.py`)

**What:** a passive run crawls the target through the guard proxy, runs the checks, asks the
model to review a few screenshots for visual problems, and writes steps, bugs, cost and a
summary to Postgres. `uv run worker scan URL` does the same without a database and writes
`reports/<time>/report.json`.

**How:** each visited page is saved as a `visit` step immediately (live progress) and the Stop
flag is checked after each page. Screenshots go through a `Storage` interface (local disk, or an
S3-compatible bucket in production) keyed by `<run id>/page-001.png`. Model findings are `candidate` bugs; the review stops when the
run's cost budget is used up.

**Weak spots:** the screenshot review sends full-page screenshots (not downscaled yet); it
reviews the first N pages rather than choosing the most interesting ones.

**Interview Q&A**
1. *Why write each step as it happens?* The live run page polls the database; committing per
   page makes progress visible within a second and keeps partial results if the run crashes.
2. *Why separate "confirmed" and "candidate" bugs?* Deterministic findings have hard evidence.
   Model findings can be wrong; they wait for replay verification.
3. *What did the storage interface buy you?* Moving screenshots to S3 (run 4) was one new class,
   `S3Storage`; nothing that reads or writes screenshots changed.

---

## Agent loop (`apps/worker/src/worker/agent/`)

**What:** interactive mode. Each step: observe the page → the model calls exactly one tool →
the worker checks it against the safety rules → runs it → logs it. Ends on `finish`, a budget
(steps, time, cost), loop detection (same action 3× in a row without changing the page, or 6× in a row) or the Stop button.

**How:**
- `observe.py` tags visible interactive elements with `data-agent-id`, lists them as
  `[id] role "name" value/state`, adds new console/network events, the last 12 steps, bugs
  already reported, and the page text inside `<page_content>` (untrusted). A screenshot is
  attached only on a page's first visit, after the URL changes, or when the model asks.
- `tools.py`: click, double_click, type, select, navigate, go_back, reload, scroll, set_viewport,
  take_screenshot, note, report_bug, dismiss, finish. Every tool has a `reasoning` argument (shown in the timeline).
- `policy.py`: the deny list (`DENY_RULES`, by category: payment, commitment, subscription,
  destructive, account, outbound; the README's safety table lists them), card numbers only on the
  demo shop, and `Budget`.
- `loop.py`: `AgentRun` ties it together; callbacks save steps and bugs to the database live.
- `prompt.py`: a fixed system prompt (cacheable) with the testing approach, reporting rules,
  severity rubric and the untrusted-content rule.

**Why:** the model decides, the worker enforces. Safety and budgets live in code, so a
confused or manipulated model can't skip them. One request per step with a stable prefix
keeps cost per step flat and cacheable.

**Weak spots:** the accessible-name logic is an approximation of the browser's real algorithm.
The memory is only the last 12 steps. Navigate does a full reload, which loses in-memory state
(the prompt steers the model to click instead). A small local model often clicks around
without reporting; quality depends heavily on the model.

**Interview Q&A**
1. *How do you stop the agent from doing something destructive?* Every action is checked by
   the worker before it runs: mode rules, a deny list on the element's text, link and form
   action, card numbers only on the demo shop, and navigation only on the target's origin. A
   blocked action is logged and shown to the model, which picks something else.
2. *How do you defend against prompt injection?* The system prompt says page content is data,
   page text is fenced in a `<page_content>` block (and a fake closing tag in the page is
   neutralised), and the tools can't reach anything outside the browser. Even a fully
   "convinced" model can only click around the target site within budget.
3. *Why give the model numbered elements instead of HTML?* It's 10–50× fewer tokens, so it's
   cheaper and faster, and the model can only target elements that exist; the worker keeps the
   precise locator.

---

## Replay verification and dedup (`apps/worker/src/worker/verify.py`, `execute.py: verify_and_dedupe`)

**What:** after a run, every candidate bug (anything the model reported) is replayed in a fresh
browser context and either confirmed or dismissed with a reason. Then the cheap model merges
duplicates. Deterministic findings are confirmed without replay.

**How:** each agent step stores the role and name of the element it acted on. Replay opens the
start URL in a new context (no cookies, no state) and repeats the steps with
`get_by_role(role, name)` (falling back to exact text). It compares the page just before and just
after the action under test (text, values, totals, requests, dialogs), so claims like "nothing
happens" are settled by measurement. Otherwise the model gets the comparison and a screenshot with
the bug's title, expected and actual, and must answer `{"reproduced": true|false, "reason": ...}`; anything unclear
counts as false. If a step can't be repeated, the bug is dismissed without a model call, and the
reason says the replay couldn't get there. Dedup sends a numbered list of
the surviving bugs to CHEAP_MODEL; each duplicate is dismissed with "duplicate of: …" and
linked by `duplicate_of_id`, always keeping the deterministic report when one is involved.

**Why:** models report things that aren't there. A second, independent look at a clean
re-creation of the steps filters many of them out, and a strict "unclear = no" rule trades a
little recall for much better precision, which is what a team acting on the report needs.

**Weak spots:** replay depends on role/name being stable. In-memory state reached via a full-page
navigate can't be reproduced, and an app that makes new random data on every load (react-admin's
demo) breaks replay. The verifier is the same model family as the reporter, so they can share blind
spots. Runs 2, 3 and 5 and the fixes after benchmark v4 changed this part most: see their sections.

**Interview Q&A**
1. *Why replay in a fresh context instead of re-asking the model about the original screenshot?*
   A fresh context proves the bug comes from the steps, not from leftover state, and gives the
   verifier evidence it hasn't seen yet instead of asking it to agree with itself.
2. *Why does an unclear verdict count as "not reproduced"?* False alarms cost a team's trust and
   time. Requiring a clear yes makes the report something people act on; dismissed bugs stay
   visible with their reason, so nothing is silently lost.
3. *Why use the cheap model for dedup?* It's a comparison of short texts, not a judgement about
   the app, so a small model does it well at a fraction of the price.

---

## Web app (`apps/web`)

**What:** Next.js 16 (App Router) + Tailwind 4 + shadcn/ui. Pages: landing (`/`), dashboard
with the run form and recent runs (`/dashboard`), run history (`/runs`), live run + report
(`/runs/[id]`), targets with their specs and journeys (`/targets`), the benchmark (`/benchmark`),
settings with usage and audit log (`/settings`), shared reports (`/share/[token]`), invitations and
sign-in. API routes: the ones the pages use (runs, stop, resume, report, screenshots, settings) and
the public API (`/api/v1`).

**How:**
- `lib/runs.ts` is the only place that reads/writes runs; every function takes a
  `workspaceId` and filters by it. `lib/workspace.ts` decides the workspace for a request.
- `lib/targets.ts` validates the form (http(s) only, interactive only on the demo shop or a
  verified domain). The worker enforces the same rules again.
- `components/run-view.tsx` is a client component: it gets the run from the server on first
  render, then polls every 1.5 s until the status is final. The timeline shows each step with its
  reasoning, thumbnail and any blocked action; the report shows bug cards sorted by severity
  with copy-as-GitHub-issue / Jira buttons (`lib/export.ts`, pure functions with tests).
- `/api/files/[...key]` serves screenshots only if the key's run belongs to the workspace, and
  refuses keys that would escape the data folder.
- `lib/contracts/types.ts` is the TypeScript copy of the worker's bug shape; a Vitest test
  compares it with `schema.json` (exported from the Pydantic models).

**Why:** server components fetch data close to the database; only interactive pieces (form,
polling, copy buttons) are client components. Validation lives in small pure functions so it's
unit-tested; the e2e test proves the whole loop through the real worker.

**Weak spots:** polling every 1.5 s per open tab is fine for a demo, wasteful at scale (SSE +
`LISTEN/NOTIFY` would fix it). A missing run renders the not-found page with HTTP 200 (Next
streams the loading state before `notFound()` runs).

**Interview Q&A**
1. *How does the browser see live progress if the worker never talks to the web app?* The
   worker commits a step row per action; the run page polls an API route that reads those rows.
   Postgres is the shared state.
2. *Why validate the URL in the web app if the worker checks it too?* Different jobs: the web
   app gives a friendly message before anything is queued; the worker is the security
   boundary and must never trust its input.
3. *How do you stop one customer seeing another's screenshots?* Screenshot keys start with the
   run id; the file route looks the run up scoped to the caller's workspace before reading the
   file, and normalises the path so `../` can't escape the folder.

---

## B2B foundations (`apps/web/lib/auth*.ts`, `workspace.ts`, `limits.ts`, `domains.ts`, `share.ts`, `settings-data.ts`)

**What:** sign-in (GitHub, email magic link, dev demo user), a workspace per user that others can
be invited to, workspace-scoped data, domain verification for interactive mode, a monthly run quota with a
usage page, an audit log, revocable read-only share links, and limits for signed-out visitors.

**How:**
- `currentContext()` returns `{workspaceId, userId, signedIn}` for every request: the user's
  workspace from the JWT, or the public demo workspace for visitors. Every query filters by it.
- `startRun()` is the one gate before a run is queued: validation, visitor rules (demo shop
  only, 5/hour/IP), quota (runs since the 1st of the month), then an audit log entry.
- Domains: add → verify (TXT record or well-known file containing the workspace token) →
  `verified_at` set → `parseRunInput` (web) and `is_verified_domain` (worker) allow
  interactive mode there.
- Share links: `runs.share_token` = 24 random bytes (base64url). `/share/<token>` renders the
  report read-only; revoking sets the token to null.
- Tests: `lib/b2b.db.test.ts` runs against a real Postgres: cross-workspace reads, stops and
  shares fail; verification; quota; share links; visitor limits.

**Why:** these are what make it a product a team can use safely: their data stays theirs,
interactive testing only happens on sites they own, and usage is bounded and visible.

**Weak spots:** a user belongs to one workspace at a time. Invitation links are copied by hand. The
visitor rate limit reads `X-Forwarded-For` only with `TRUST_PROXY=true`; without it, visitors behind
one proxy share a limit. The quota counts runs, not cost. No email is actually sent without SMTP settings.

**Interview Q&A**
1. *How do you guarantee tenant isolation?* Every data function takes the workspace id from
   the server-side session, never from the request body, and filters by it; a database test
   proves another workspace's run can't be read, stopped or shared.
2. *Why make domain verification support both DNS and a file?* DNS is the standard but needs
   DNS access; a file works for anyone who can deploy the site. Both prove control of the domain.
3. *How do share links stay safe?* 192 random bits can't be guessed or enumerated, the page is
   read-only (no stop, no re-share, no polling of private APIs), it's `noindex`, and revoking
   nulls the token so the old URL 404s immediately.

---

## Benchmark (`apps/worker/src/worker/benchmark.py`, `main.py: bench`, `apps/web/app/benchmark`)

**What:** `npm run bench` runs the agent N times (default 3) on the buggy shop and once on the
clean shop, matches every reported bug to `apps/demo/bugs.json`, and prints and stores recall,
precision, false alarms, average cost and duration, provider, model and git commit. The
benchmark page shows the latest score per provider, trend charts across versions, a per-bug
found/missed table, and every match decision.

**How:** runs go through the normal queue (same code path as a real run). For each surviving
report, the planted bugs on the same page are the candidates (all of them if none match the
page); the cheap model answers `{"match": id|null, "reason": ...}`. Recall = distinct planted
bugs found per run, averaged; precision = matched reports / all reports (a duplicate of a real
bug counts as real); false alarms = reports per clean run. `--rescore` re-matches the latest
result's runs without running the agent again.

**Why:** a testing tool without a measurement is a demo. Saving each match decision makes the
score auditable: the first real benchmark said 0% recall, and the saved decisions showed in
seconds that the model had answered `"match": "2"` (a string) while its reason said "matches
bug 2". A test now pins that.

**Weak spots:** nine judgement bugs is a small sample (one bug moves AI-only recall by 11 points),
which is why every score carries a 95% interval. The matcher is a model too, so it can be wrong; the
decision log and hand checks are the safeguard. The bugs are known to whoever tunes the prompt; the
holdout app and the real-world bugs guard against overfitting. Cost of the
matching calls isn't included in cost per run.

**Interview Q&A**
1. *How do you measure precision for an agent like this?* Every report the user would see is
   matched to the known bug list; reports that match nothing are false positives. The clean
   build gives a second, stricter number: anything reported there is wrong by definition.
2. *Why use a model to match reports to known bugs?* Reports are free text ("total wrong for 2
   mugs" vs "cart total ignores quantity"); exact matching would undercount. The page narrows
   the candidates, and every judgement is stored so a human can audit it.
3. *What did the benchmark tell you?* First, that a local 8B model explores but doesn't judge: 33%
   recall, all from the deterministic checks. Then that a stronger model in the same loop barely
   helps, and that a different harness does: deep mode reached 78% of the shop's judgement bugs
   where the loop stays at 33–40%.

---

## Run 2: safety hardening (`agent/policy.py`, `agent/loop.py`, `config.py`, `urls.py`)

**What:** four rules the worker enforces whatever the model asks for.
- *Dev mode is opt-in.* `dev_mode` defaults to `False`; only `DEV_MODE=true` lets the browser
  reach the demo shops on localhost.
- *Safe mode is a rule table.* `DENY_RULES` lists final or destructive actions by category
  (payment, commitment, subscription, destructive, account, outbound).
- *The agent stays on the target site.* Three checks in `loop.py`: at the start (the target
  must not redirect elsewhere), before a click (a link to another site is refused) and after
  every action (`_return_to_site` goes back if the page left).
- *Loop detection counts repeats without effect.* `Budget.record(..., changed=)`.

**How:**
- `deny_reason(element, is_demo_target)` builds five fields from the element (text,
  aria-label, button value, link, form action) and tries each rule's regex on each. URLs go
  through `url_words` first: host dropped, `%20` decoded, camelCase split, punctuation turned
  into spaces, so `\bplace\s+order\b` matches `/checkout/place-order`.
- `is_same_site(url, target)` is true for the same origin (scheme + host + port) or for the
  https version of an http target on the same host and default ports.
- `_execute` returns `(result, changed)`, where changed means the URL, the page text or the
  scroll position is different. `Budget` keeps two counters: `_idle` (identical actions in a
  row that changed nothing, limit 3) and `_same` (identical actions in a row, limit 6).

**Why:** each closes a way the agent could do harm or waste a run: reaching our own network,
committing to a purchase on a customer's site, typing into a site nobody verified, or being
stopped for doing legitimate repeated testing.

**Weak spots:** the deny list is English only and keyword based, so an icon-only "trash"
button with no label passes, and "Remove filter" is blocked. Origins are compared strictly, so
a login on `auth.shop.example` can't be tested from `shop.example`. A new tab opened by a link
isn't followed. "Changed" is text based: a change that only alters colours looks like nothing.

**Interview Q&A**
1. *Why is safe mode in the worker and not in the prompt?* A prompt is a request; the model
   can ignore it, and page text can talk it out of it (prompt injection). The worker checks
   every tool call before running it, so the rule holds whatever the model decides.
2. *Why check the page's site after the action as well as before?* Before the click you can
   only read what the element says: a link has an href, a button doesn't. A button, a form
   submit or a script can go anywhere, so the only reliable check is where the page ended up.
3. *Why two loop counters?* "Same action three times" stopped runs that clicked "+" three
   times, which is exactly how you test a quantity bug. Counting only repeats that changed
   nothing fixes that, but a model adding to the cart forever changes the page every time, so
   a second, higher limit catches that case.

## Run 2: web hardening (`lib/limits.ts`, `lib/socket-address.ts`, `instrumentation.ts`, `lib/runs.ts`, `lib/share.ts`, `lib/domains.ts`)

**What:**
- *Client IP you can't fake* for the visitor rate limit.
- *Atomic quota:* a burst of requests can't exceed the monthly quota.
- *Shared reports show their screenshots,* and a share token opens only its own run's files.
- *Domain verification connects to the address it checked.*

**How:**
- `instrumentation.ts` runs once at server start and wraps `http.Server.prototype.emit`; for
  every "request" event `stampSocketAddress` writes the socket's peer address into the
  `x-socket-address` header, replacing anything the client sent. `clientIp` reads that header,
  or, with `TRUST_PROXY=true`, the entry of `X-Forwarded-For` that our own proxy appended.
- `startRun` runs in `db.$transaction`: lock the workspace row with `SELECT ... FOR UPDATE`,
  count, then insert. A second request for the same workspace waits at the lock and then
  counts the first one's run.
- `canReadFile(key, {workspaceId, shareToken})` looks for the run named in the file path
  either in the caller's workspace or with that share token. `fileUrl(key, token)` adds
  `?share=` on shared pages.
- `fetchPinned(url, ip)` passes `lookup: pinnedLookup(ip)` to `https.get`, so Node connects to
  `ip` without asking DNS again.

**Why:** all four were holes found in review: a spoofable header, a race, a broken feature,
and a time-of-check/time-of-use gap.

**Weak spots:** the socket stamp patches a Node built-in and doesn't exist on edge runtimes.
The row lock serialises all starts in one workspace, including the public demo workspace all
visitors share. Screenshots are cached by the browser for an hour, so a revoked link's images
can still show from cache. Verified domains are never re-checked.

**Interview Q&A**
1. *Why is the left-most X-Forwarded-For entry unsafe?* Each proxy appends the address it saw.
   The left side is whatever the client sent, so only the entries written by proxies you
   control can be trusted, and those are on the right.
2. *What is a check-then-act race, and how does the lock fix it?* Two requests both read
   "49 of 50 used" before either inserts, so both insert. `FOR UPDATE` makes the second
   request wait until the first transaction commits, so it reads 50.
3. *What is DNS rebinding?* You resolve a name, check the address is public, then connect by
   name; the client resolves again and the attacker's DNS now answers a private address.
   Connecting to the address you checked removes the second lookup.

## Run 2: tester's tools and a richer observation (`agent/tools.py`, `agent/observe.py`, `agent/prompt.py`, `review.py`)

**What:** new tools (`double_click`, `reload`, `set_viewport`, `note`), phone-width screenshots
in the passive scan, field states and positioned messages in the observation, changed values
first in "what changed", and a QA test charter in the system prompt.

**How:**
- `_execute` handles the new actions; `set_viewport` resizes the page and asks for a screenshot
  next step; `note` appends to `Memory.notes`, which `build_observation` prints every step.
- `COLLECT_ELEMENTS_JS` adds `required`, `invalid` and `described` per field.
  `COLLECT_MESSAGES_JS` finds visible `[role=alert|status]`, `[aria-live]` and error-looking
  classes, and assigns each the field in the same group (walking up at most 4 parents) or the
  closest overlapping field within 60 px.
- `text_changes` groups lines by "shape" (digits replaced by #), so `Subtotal: $12.00` and
  `Subtotal: $24.00` pair up and print as a change.
- `visit_page` takes a second full-page screenshot at 375×812; `review_screenshots` reviews
  both and marks phone findings `evidence.viewport = "mobile"` so `verify_bug` checks at 375 px.

**Why:** each one closes a gap between what a human tester can see or do and what the agent
could. The charter is generic on purpose; a test fails if any demo-app detail leaks into it.

**Weak spots:** "next to" is a heuristic: unusual layouts (errors in a toast at the top of the
page) won't be tied to a field. Error classes are English-ish (`error`, `invalid`, `alert`).
Phone screenshots double the review cost of a passive scan. The charter makes the prompt longer,
which small local models follow less reliably.

**Interview Q&A**
1. *Why not just give the model the HTML?* It is large and mostly noise, so it costs more and
   small models get lost in it. A short list of numbered controls with their state, plus the
   messages and where they sit, carries what a tester actually looks at.
2. *How do you keep the prompt from overfitting to your own demo?* The charter only names
   techniques, never sites or bugs, and a unit test reads `bugs.json` of both demo apps and
   fails if any title, product name, code or address appears in the prompt or tool text.
3. *Why does the note tool help?* Each model call only sees the current observation. To check
   "did the total double?", the agent needs the old total; a note keeps it in view.

## Run 2: replay that clicks the right thing (`verify.py: find_target`, `execute.py: replay_plans`)

**What:** replay finds the exact element the agent acted on or fails with a reason; it tries a
short replay from the last navigation first; dedup runs before replay.

**How:**
- `Element.target()` stores role, name, `nth`/`count` among same role+name, `context` (first
  nearby line that isn't its own label, from `CONTEXT_JS`) and `css` (from `CSS_PATH_JS`).
- `find_target` tries, each only if it yields exactly one element: role+name, then the match
  whose `CONTEXT_JS` equals the recorded context, then the CSS path if it points at one of the
  matches, then `nth` if today's count equals the recorded count. Otherwise `ReplayError`.
- `replay_plans` returns `[(last navigate URL, steps after it), (target, all steps)]`; blocked
  steps are dropped; a viewport change before the navigate is carried into the short plan.
- `verify_and_dedupe` runs `_dedupe` first (keeping deterministic findings as the original),
  then replays only agent candidates.

**Why:** "first match" made verdicts about the wrong element; full replays repeated side
effects; and agent restatements of server errors were dismissed by a replay that can't show a
failed request.

**Weak spots:** context is the first nearby line, which may be the same for two cards ("Sale!").
A CSS path breaks when the page structure changes. Starting at the last navigation can miss
state built earlier in local storage; the full replay is the fallback, at the cost of a second
model call. Dedup quality depends on the cheap model.

**Interview Q&A**
1. *Why fail instead of clicking the first match?* A wrong click produces a confident wrong
   verdict, which is worse than "could not replay": the latter is visible and honest.
2. *Why replay from the last navigation first?* A full page load resets in-memory state, so
   earlier steps matter less, and skipping them avoids repeating side effects like placing an
   order. If it doesn't reproduce, the full replay still runs.
3. *Why dedup before replay?* Deterministic findings have hard evidence. If the agent reports
   the same failed request, replaying it can only fail (the model can't see a network error in
   a screenshot) and would dismiss a real bug. Merging it first avoids that.

## Run 2: honest benchmark and the holdout app (`benchmark.py`, `main.py: bench`, `apps/demo2`, `apps/web/app/benchmark`)

**What:** the benchmark reports AI-only recall next to overall recall, scores a second app the
agent is never tuned against, records the judge, and keeps the original commit on a rescore.

**How:**
- `PlantedBug.detection` comes from `bugs.json`. `score()` computes recall over all planted
  bugs and over those with detection "agent"; `per_bug` stores the detection too.
- `run_benchmark` queues four groups of runs (shop buggy/clean, holdout buggy/clean) and
  `score_runs` scores each app against its own `bugs.json`; the holdout scores sit in
  `BenchmarkScores.holdout` and in their own columns (`holdout_ai_recall`, ...).
- `rescore_latest` passes the stored `git_commit` through and sets `rescore_commit`.
- `apps/demo2` is built like the shop: every bug behind `bug(n)`, a fake API in the Vite dev
  server, `verify/bugs.e2e.ts` checking each bug is present on 5175 and absent on 5176.
- The web page's helpers (`percentOrDash`, `judgeLabel`, `commitLabel`, `holdout`) show a dash
  or "not recorded" for older rows rather than a misleading 0%.

**Why:** a single recall number mixed what every model gets for free with what only a good model
finds, and nothing showed whether the agent was learning the shop.

**Weak spots:** the holdout is small (6 bugs, 2 runs), so one found bug moves its recall by
25 points. Both apps are written by the same person, in the same style, so they share more than
real sites would. The judge is still a model: a weak judge can mis-score both apps.

**Interview Q&A**
1. *Why report AI-only recall?* The deterministic checks find their bugs for every model, so
   overall recall makes a weak and a strong model look alike. AI-only recall isolates the part
   the model is responsible for.
2. *What does the holdout prove, and what doesn't it?* It shows the techniques work on an app
   the prompt was never adjusted for. It doesn't prove the agent works on any real site: both
   apps are small and written by us.
3. *Why keep the original commit on a rescore?* The scores describe the runs, and the runs were
   made with the old code. Labelling them with the new commit would claim the new code was
   measured when it wasn't.

## Run 2: live browser pane (`components/live-pane.tsx`, `lib/live-pane.ts`, `agent/loop.py: _observe`)

**What:** on the run page, the screenshot the agent looked at, the element it chose outlined,
the action and its reason, a step counter and a filmstrip of earlier steps.

**How:** the worker takes one viewport screenshot per step before the action and stores it
with the target's bounding box (from `getBoundingClientRect`, in viewport pixels) and the
viewport size in the step's `args`. `outlineStyle(box, viewport)` turns the box into CSS
percentages, clipping a partly off-screen box and drawing nothing for one entirely off screen.
The pane follows the newest step unless one is picked in the filmstrip.

**Why:** percentages keep the outline aligned at any display size without measuring the image.
Reusing the screenshot the model saw makes the pane honest: it shows exactly what the agent saw.

**Weak spots:** it updates every 1.5 s, so fast steps can be skipped (the filmstrip has them
all). Older runs have no boxes. A box is where the element was when the page was read; an
animation could move it before the click.

**Interview Q&A**
1. *Why percentages for the outline?* The screenshot is displayed scaled. Dividing the box by
   the viewport size gives positions that scale with the image, so no resize handling is needed.
2. *Why take the screenshot before the action?* "What is it about to click" needs the element
   on screen; after a click it may be gone or the page may have changed.
3. *How would you make it truly live?* Stream screencast frames (Chrome DevTools Protocol
   `Page.startScreencast`) over a WebSocket or SSE; the step data stays the same.

## Run 2: any model (`llm/openai_compat.py`, `llm/claude_cli.py`, `model_configs.py`, `secret_box.py`, `apps/web/lib/model-*.ts`, `secret-box.ts`)

**What:** an OpenAI-compatible client, per-workspace models with encrypted keys and a Test
connection check, a model picker on the run form, a leaderboard, and a local-only claude-cli.

**How:**
- `OpenAICompatClient` builds `messages` (system, then user content with an optional
  `image_url` data URL), `tools` as functions, `tool_choice: auto`; it reads `tool_calls` or a
  JSON call in the text. The key is a `SecretStr` and is redacted from error messages.
- Web: `createModelConfig` encrypts with `encryptSecret(key, workspaceId, MODEL_KEYS_SECRET)`;
  views only carry `keyHint`. `probeModel` checks endpoint safety, then a tool call and an
  image. `startRun` calls `usableModel` (own workspace + passed probe).
- Worker: `client_for_run` loads the run's model, checks workspace and probe, decrypts with the
  workspace id, checks the endpoint resolves to public addresses, builds the client. The runner
  records the run's provider and model and fails the run with the reason if any check fails.
- `ClaudeCliClient` runs `claude -p --output-format json`, lists the tools as JSON schemas in
  the prompt, validates the answer, retries once.

**Why:** "bring any model" is the product's main promise, so the safe parts (key storage,
isolation, SSRF) are enforced on both sides and tested, and the leaderboard shows how a model
does before anyone relies on it.

**Weak spots:** the worker checks the endpoint's address but the HTTP client resolves it again
(DNS rebinding is possible between the two). No key rotation. Prices are typed in by the user.
Models differ in tool-calling quirks that one client can't all smooth over. claude-cli spends
the owner's plan limit and is slow per step.

**Interview Q&A**
1. *How is workspace A prevented from using workspace B's key?* Every query filters by
   workspace, `startRun` and the worker both check the model's workspace, and the ciphertext
   is bound to the workspace id as AES-GCM associated data, so even a copied row won't decrypt.
2. *Why probe tool calling and vision before a run?* The agent can't act without tool calls
   or see layout without vision. A two-request check gives a clear error up front instead of
   a run that fails or wanders.
3. *Why one OpenAI-compatible client instead of SDKs per provider?* Most providers expose the
   same chat-completions shape; one small client covers them, and its request can be read and
   explained in full.

## Run 2: what the measurements taught (D52, `execute.py: replay_plans`, `agent/loop.py: element_number`, `observe.py` roles)

**What:** four small, generic fixes found by reading the steps of real runs rather than the scores:
replay also starts from the agent's last return to the start page; the prompt says a note never
replaces report_bug; element ids written as "[10]" or "10" are understood; number inputs are
recorded with their ARIA role, "spinbutton".

**Why:** each one cost a real bug or a step in a measured run. The scores alone (0% for Gemma)
said nothing about why; the step log did.

**Weak spots:** the Sonnet run showed replay was still the bottleneck: it lost two correct reports.
Run 3 found why (the next section, D53).

**Interview Q&A**
1. *Your agent's score went down after you improved the prompt. What did you do?* Read the run's
   steps. The model had seen the bug but used the new note tool instead of reporting it, and the
   verifier threw away a correct report. Both were fixed in a way that helps on any site.
2. *Why does an ARIA role matter for replay?* Replay finds elements again with Playwright's
   `get_by_role`, which uses the browser's real role. Recording a different role means the
   lookup can never match.
3. *How do you make sure fixes aren't tuned to your demo shop?* Each fix is phrased as general
   tester behaviour, a test checks no demo-app detail reaches the prompt, and the holdout app,
   never tuned against, is scored next to the shop.

## Run 3: replay that waits for the page, and starts clean (`verify.py`, `execute.py: verify_and_dedupe`, `scan.py: guarded_browser`, `reverify.py`)

**What:** before each element step, replay waits (at most 5 s) until the browser is on the page
the agent was on and something matching the target exists. After the last step it waits until
the page's DOM has been quiet for 500 ms (at most 3 s) before the judge looks. Each replay plan
gets a fresh browser context (one browser and safety proxy for the whole run). Steps that
errored in the agent's own run are skipped. Each failure is stored with a kind
(`element_not_found`, `ambiguous_element`, `page_differs`, `timeout`, `navigation_error`,
`action_failed`, `no_element_recorded`), the step number and a detail, in
`bug.evidence.replay_failure`. `uv run worker reverify <run>` replays an old run's reports
read-only, and adds a judge's verdict with `--judge`.

**How it was found:** by replaying run be495c9f's stored steps offline. A fresh context per
replay failed exactly like the run, which ruled out the first guess (shared context) as the
cause of those failures. The page text showed the home page while the URL already said
`/products/6`. A client-side (pushState) link changes the URL without a page load, so "wait for
network idle" returns at once, and `locator.count()` doesn't wait at all.

**Why:** a correct report thrown away by the verifier is worse than a miss, because nobody sees
it. Result: 6 of 6 of Sonnet's reports from that run replay now (4 failed before), including
bugs 5 and 8, and all 16 earlier confirmed reports still replay.

**Weak spots:** a route that shows "Loading…" for more than 500 ms can still be judged too
early. A page whose URL differs between runs (an order id) costs up to 5 s per step before
replay tries anyway.

**Interview Q&A**
1. *Why did replay fail when the same steps worked by hand?* By hand there's always a pause.
   Replay acted within milliseconds of a client-side navigation, before the route had drawn its
   form, and nothing waited for it, because there was no page load to wait for.
2. *Why a fresh browser context per replay?* Cookies and localStorage from one replay (a cart, a
   sign-in) leaked into the next and changed what the judge saw (`Cart (6)` instead of
   `Cart (3)`). A context is cheap; a new browser per replay isn't, so there's one browser and
   many contexts.
3. *How do you know the fix didn't break what worked?* `reverify` replayed every confirmed agent
   report of 11 older runs: all 16 still replay. A new test replays two reports in a row where
   the first leaves state behind.

## Run 3: what verification throws away (`benchmark.py: score, stage_of, staged_match`, `lib/benchmark.ts: verification`)

**What:** the benchmark now sends every report to the judge, including the ones verification
dismissed, and records how each one ended: verified, judge said no, could not replay (with the
failure kind), or duplicate. The scores the customer sees (recall, precision) still count only
surviving reports. New numbers: recall and AI-only recall *before* verification, false alarms
before verification, the funnel (reported → verified, duplicates, discarded at replay by
reason), **correct but discarded**, and bugs lost. They appear in `bench` output, the
leaderboard and each latest-score card.

**Why:** run 2's lost Sonnet reports didn't show up in any number. A high "correct but
discarded" says verification is too strict. A big drop in false alarms from before to after
says it earns its keep.

**Weak spots:** the before-verification numbers depend on the judge matching reports that
weren't confirmed, which is the judge's least certain case. Duplicates aren't judged (they would
only repeat their original's match).

**Interview Q&A**
1. *What is "correct but discarded"?* A report that matches a planted bug but failed
   verification. It measures the verifier's false negatives, the cost of being strict.
2. *Why keep recall "after verification" as the headline?* It's what the customer gets. The
   before number is a diagnostic: it shows what the agent saw.
3. *Why store this in JSON details rather than columns?* Nothing sorts or filters on it. The
   page reads it from the row it already loads, so no migration was needed.

## Run 3: the sign-in flake (`app/layout.tsx`, `e2e/signin.e2e.ts`, `e2e/signin-loop.mjs`)

**What:** removed next-auth's `<SessionProvider>`. Nothing used `useSession`, and its
`/api/auth/session` requests on page load raced the sign-in button's CSRF token.

**How it was found:** a loop script signed in 50 times in fresh browsers and logged every auth
response when an attempt failed. 2 of 50 failed, each with `POST /api/auth/callback/demo` sending
the browser to Auth.js's "CSRF mismatch" redirect. Auth.js mints a new CSRF cookie for every auth
request that arrives without one, so the page's own session requests could overwrite the cookie
after the button had read its token. After the fix: 0 of 50 three times (one at a time, four in
parallel, and right after a server restart). The e2e retry helper is gone.

**Interview Q&A**
1. *How do you debug a 1-in-25 flake?* Make it happen on demand (a 50× loop), record everything
   on failure (the auth responses), and read what differs from a success.
2. *Why remove a component instead of retrying?* A retry hides a race that real users hit. The
   provider did nothing the app needed.
3. *What guards against it coming back?* An e2e test asserts the sign-in page makes no auth
   requests before the click.

## Run 3: the queue under load, and leases (`queue.py: Heartbeat, recover_expired_leases`, `runner.py`, `scripts/db_perf.py`, `docs/DATABASE.md`)

**What:** a test runs 8 workers at once against 300 queued runs and proves each run is claimed
exactly once. Runs now have a lease: `heartbeat_at` is renewed every 15 s by a background
thread. Any live worker fails runs silent for 60 s, in one conditional UPDATE, using the
database clock. A worker that was only frozen re-reads its run under a row lock before writing
the final status, so it can't undo the recovery. `scripts/db_perf.py` seeds 10k runs and 500k
steps in a throwaway database and EXPLAINs the hot queries. One index came out of it
(`benchmark_results(created_at)`). `docs/DATABASE.md` explains every table, key, index and the
queue.

**Interview Q&A:** see the end of `docs/DATABASE.md` (SKIP LOCKED, dead workers, proving an
index helps).

## Run 3: charter reminder (`agent/loop.py: untried_techniques`)

**What:** every observation lists the charter techniques the run hasn't used yet: an unusual
value in a field, double_click, reload, mobile viewport. Each one disappears once used.

**Why:** over 11 runs Gemma 12B used double_click, reload and the mobile viewport 0 times, so
bugs that need them were never triggered. A long charter in the system prompt is read once; a
short line in every observation is in front of the model at every step.

**Weak spots:** "unusual value" is a heuristic over the typed text: 0, 2+, negatives, very long
text, special characters, empty, or a malformed email in a field whose name mentions mail. A
weak model may tick a technique off once and never use it where it matters.

**Interview Q&A**
1. *Isn't that tuning to the benchmark?* The four techniques are standard exploratory testing
   heuristics, and the reminder knows nothing about any site. The holdout app, never tuned
   against, decides whether it stays.
2. *Why not put it in the system prompt?* It's already there. The system prompt stays
   byte-identical for caching, and a weak model follows what's in front of it each step.
3. *How do you know it changes behaviour?* Count technique use per run before and after
   (MISS_ANALYSIS) and compare holdout recall.

## Run 3: what the measurements taught (`docs/MISS_ANALYSIS.md`, D59–D62)

**What:** two Gemma benchmarks (before and after the charter reminder) and one Sonnet benchmark,
read per bug and per step: did the agent reach the bug's page, trigger the bug, report it, and
did verification keep it?

**What it showed:** after the replay fix (D53) verification is no longer the bottleneck: 0
correct reports discarded for Gemma, 1 for Sonnet. With the reminder (D59) Gemma reaches 7 of
12 judgement-bug states, but reports 1. Sonnet reports most of what it reaches: shop AI-only
38%, holdout 25%. For a small model the limit is recognising that a state is wrong.

**Weak spots:** 3 Gemma runs, 2 holdout runs, one Sonnet benchmark: small samples, and a
single run swings a bug from 0/3 to 2/3. The clean builds turned out to have real bugs, so
"false alarms" on them overstate Sonnet's noise. Bug 7 needs a guessed code.

**Interview Q&A**
1. *How do you know a change helped and isn't noise?* Count the behaviour it targets (technique
   use went 0 → 1 per run), not only the score, and check the holdout didn't drop.
2. *Why did Sonnet get "false alarms"?* It found real bugs in the clean build that aren't in
   the planted list. A benchmark's clean build has to be audited too.
3. *What would you do next?* Help the model compare expected with actual after each
   state-changing action, then measure on the holdout first.

## Run 4: expected vs. actual (`agent/expect.py`, `agent/loop.py: _compare, _unresolved_gate, _dismiss`, `agent/tools.py`)

**What:** before a state-changing action (click, double_click, select, reload, set_viewport) the
model writes `expect`: one line of what should happen, with concrete values ("Total: $36.00",
"'Profile saved'", "/cart"). The worker snapshots the page before the action and compares
afterwards, without another model call:
1. `Effect`: what changed: URL, lines added and removed, field values (`Quantity: 0 → 1`;
   password fields are never read), new console errors and failed requests.
2. `mismatches()`: the model expected a change and nothing changed; or a value it predicted
   (amount, number, quoted text, path) is nowhere in the page text, the fields or the URL.
   Numbers compare by value ($1,236 = 1236.00); values after "not" and dates are ignored.
3. A mismatch becomes a `Candidate`. The next observation shows it under UNRESOLVED MISMATCH;
   the model must `report_bug` (which resolves it) or `dismiss` it with a reason. Any other
   action is refused once; the second time the candidate expires as "ignored", so a stubborn
   model can't stall the run.

**Why:** run 3 showed Gemma reaching 7 of 12 bug states and reporting 1: it acted, glanced at
"ok" and moved on. Writing the expectation first makes the model do the arithmetic before it
sees the answer, and the deterministic comparison puts the contradiction in front of it. It's
the human tester's habit ("I expect $36") turned into a protocol.

**Cost:** about 20 output tokens per checked action for `expect`, and a candidate line only
when there is a mismatch. No extra model call. The comparison is a few string operations.

**Weak spots:** the check only knows what the model wrote: a vague "page updates" catches
only "nothing changed". A wrong expectation (the model miscalculates) creates a candidate it
must dismiss, costing a step. Values present anywhere on the page count as found, so "$12"
expected for a line and also shown elsewhere passes.

**Also in J1:**
- `ModelTimeout` (Ollama's read timeout): the loop retries the decision once with a
  `trimmed` observation (first line of the task, 30 elements, 4 recent steps, 800 characters of
  page text, no image). A second timeout ends the run cleanly (D61).
- claude-cli: if the CLI reports `permission_denials` (the model tried to call a tool
  natively), the answer is not taken; one corrective message says it does have the listed
  tools and must answer with the JSON object.
- `bench --holdout-first`: judge a change on the holdout before spending hours on the shop.

**Interview Q&A**
1. *Why not ask the model "was that right?" after every action?* That is a second model call
   per step (double cost and time) and a weak model says "yes". Writing the expectation first
   is cheaper and the comparison is deterministic.
2. *Isn't refusing actions until a mismatch is resolved heavy-handed?* Only once per
   candidate, then it expires. The point is that a contradiction can't scroll out of view.
3. *How do you know it helps and isn't benchmark tuning?* Nothing in it knows any site; it is
   kept only if the holdout (never tuned against) doesn't drop and clean-build false alarms
   don't rise (MISS_ANALYSIS, run 4).

## Run 4: testing apps behind a login (`login.py`, `login_checks.py`, `scan.py: guarded_browser`, `agent/loop.py`, `lib/login-setups.ts`)

**What:** a workspace saves, per site, how to sign in with a test account: a login form (URL,
username, encrypted password, optional selectors) or a recorded sign-in (Playwright storage state,
encrypted). Before a run, the worker signs in; every browser context it opens (crawl, agent,
each replay) is signed in. The agent never gets the credentials.

**How the secrets stay secret:** the password and storage state are AES-256-GCM encrypted (the
same scheme as model keys); views only say "saved". In the loop, the password and username are
scrubbed from every observation, step, bug report and replay prompt (`LoginConfig.scrub`), and
password fields are masked in every screenshot (`mask=[input[type=password]]`). Test sign-in
stores only ok/failed and a scrubbed reason.

**How the session stays alive:** logout, change/reset password and delete/close account are
denied on every target (even the demo shops, where the normal deny list is off). The crawler
skips logout links. If an action lands on the login page without the agent going there itself,
the session ended: the worker signs in again (max 3) and goes back.

**Why only on verified domains:** signing in submits credentials to a site. A worker that does
that wherever a workspace says could be used to stuff credentials into someone else's login.

**Weak spots:** "signed out" means "on the login URL"; an app that shows a login modal on the same
URL isn't detected. SSO/2FA needs a recorded storage state, which expires.

**Interview Q&A**
1. *Why not give the agent the credentials and let it log in?* The model (and its provider) would
   see them, it could type them anywhere, and a weak model fails flaky login forms. A deterministic
   sign-in is cheaper, safer and testable.
2. *How do you prove the password never leaks?* `test_signed_in_run.py` runs a whole signed-in run
   and searches every stored row and every model call for the password and username.
3. *Why scrub the username too?* It's personal data and often an email; the agent doesn't need it
   to test, and reports get shared.

## Run 4: running it from CI (`lib/api-keys.ts`, `lib/api-v1.ts`, `app/api/v1`, `openapi.json`, `webhooks.py`, `examples/ci`)

**What:** API keys per workspace; `POST /api/v1/runs`, `GET /api/v1/runs/{id}`, `GET
/api/v1/runs/{id}/report[?format=junit]`; signed webhooks when a run finishes; a CI script and a
GitHub Actions workflow that fail the build on a chosen severity.

**How:** keys are stored as SHA-256 hashes (random 256-bit keys don't need a slow hash) and looked
up by a unique index; a per-key, per-minute counter in Postgres (one atomic upsert) rate-limits
across servers. `startRun` is shared with the dashboard, so the API can't bypass quota or domain
verification. JUnit maps each reported bug to a failing test case. Webhooks: deliveries are rows
claimed with SKIP LOCKED, signed with HMAC-SHA256 over "timestamp.body", retried with backoff,
sent through the same egress guard as the browser.

**Weak spots:** a fixed window lets a burst of 2× the limit across a minute boundary; the CI
script polls (10 s) instead of waiting on the webhook; one event type only.

**Interview Q&A**
1. *Why sign the timestamp?* Without it, a captured request verifies forever (replay). With it, the
   receiver rejects anything older than 5 minutes.
2. *How does the rate limit stay correct with parallel requests?* `INSERT ... ON CONFLICT DO
   UPDATE ... RETURNING count` takes a row lock; concurrent requests queue on it and each sees its
   own count (tested with 8 parallel requests against a limit of 5).
3. *What stops a webhook from hitting your internal network?* The URL is checked after DNS by the
   same guard as the browser, and the POST goes through the guard proxy, which connects only to the
   address it checked, so DNS can't change its answer in between.

## Run 4: bugs across releases (`fingerprint.py`, `triage.py`, `lib/triage.ts`, `components/bug-card.tsx`)

**What:** every finding has a fingerprint; the run page marks each finding New or Still present
compared with the target's previous run and lists what was Fixed. Members triage a finding
(confirmed, false positive, won't fix, comment); the decision follows the fingerprint into later
runs, where false positives are hidden and counted per model.

**How:** fingerprint = hash(route with ids → `:id` | category | key). Keys are chosen to survive
run-to-run noise: numbers and bundle hashes are removed from messages, agent reports are keyed by
the element they acted on, so a reworded title stays the same bug. The worker sets it on insert
(SQLAlchemy hook) and suppresses triaged false positives at the end of a run; the web computes
new/still/fixed from two runs' fingerprints.

**Weak spots:** a page whose ids are slugs (`/products/desk-lamp`) is one route per product, so the
same bug on two products is two findings; an agent report without an element falls back to title
words, which a very different wording breaks.

**Interview Q&A**
1. *Why not use the title?* Agent titles change wording every run, deterministic titles contain ids
   and numbers. The element or message, normalised, is the stable part.
2. *Why is the same message on two pages two bugs?* A developer fixes a page, not a message; and a
   false positive on one page shouldn't hide a real error on another.
3. *What does triage teach you?* A false-positive rate per model on real customer sites, not only on
   our benchmark, which is the number a buyer cares about.

## Run 4: teams, roles and tenant isolation (`lib/roles.ts`, `lib/members.ts`, `lib/tenant-db.ts`, RLS migration)

**What:** four roles with one permission table checked by every route; invitation links; an audit
log page; Postgres row-level security behind the app's own workspace filters; one default model
per workspace enforced by a partial unique index.

**How RLS works here:** the web app wraps each query in a transaction that sets
`app.workspace_id` and switches to the role `app_tenant`; policies on every tenant table compare
`workspace_id` with that setting (children through their parent). An unset setting matches
nothing. In run 4 the worker used the owner role and wasn't filtered; since run 5 it connects as
`ata_worker` and works inside the claimed run's workspace.

**Weak spots:** (run 5 moved every web query to the tenant client and gave each app its own
non-superuser role.) A removed member's runs stay in the
workspace (as they should) but their name stays on them.

**Interview Q&A**
1. *What does `SET LOCAL ROLE` give you over just a WHERE clause?* The database enforces it: a
   query that forgets the filter returns only the tenant's rows. Tested by querying with no WHERE.
2. *Why is the role read from the database on every request?* Sessions are cookies that live for
   days; a demoted admin must lose admin rights now, not when their cookie expires.
3. *How did you test authorization?* One table-driven test calls every protected route as every
   role and expects 403 exactly where the permission table says no; it caught a 403 that should
   have been a 404.

## Run 4: production readiness (`Dockerfile.web`, `Dockerfile.worker`, `docker-compose.prod.yml`, `storage.py`, `retention.py`, `lib/storage.ts`, `/api/health|ready|metrics`, `logs.py`)

**What:** container images for the web app and the worker, a production compose stack (Postgres,
an S3-compatible object store (SeaweedFS), migrations, web, N workers), screenshots in S3-compatible storage behind signed expiring
links, a retention job, health and metrics endpoints, JSON logs, SHA-pinned CI actions, and
docs/DEPLOY.md with a threat model.

**How a screenshot is served in production:** the worker uploads `<run>/<file>.png` to the bucket;
the browser asks the web app for `/api/files/<run>/<file>`; the app checks the run belongs to the
viewer's workspace (or the share token), then answers 302 to a presigned URL valid for 5 minutes.

**How a setting reaches a container (D154):** `.env.prod` is only read by Compose; a container gets the
variables `docker-compose.prod.yml` names for it, each app its own. `tests/test_prod_compose.py`
compares the file with the code, because a forgotten setting gives no error, just the default.

**Weak spots:** one Postgres (no replica); the object store is a single node; the worker image is large
(Chromium); metrics are computed per scrape with a few aggregate queries (fine at this scale,
cache them at scale).

**Interview Q&A**
1. *Why presigned links instead of streaming through the app?* The bucket stays private, the app
   doesn't spend memory and bandwidth on images, and a leaked link expires in minutes.
2. *Why are migrations a separate one-off container?* So they run once per release, before any new
   code serves traffic, and not N times in parallel from N web replicas.
3. *How do you scale?* Add worker replicas: they coordinate through Postgres (`SKIP LOCKED`, leases);
   the web is stateless behind a load balancer; the bottleneck becomes the model provider.

## Run 4: what the measurements say (MISS_ANALYSIS, "Run 4")

Gemma 4 12B, judge pinned to Gemma, three shop runs and two holdout runs per benchmark:
run 3 shop AI-only 8%, run 4 J1 8%, run 4 J7 0% (7% before verification); holdout 0% every time;
0 false alarms on the clean builds every time. The expected-vs-actual check works mechanically
(23 contradictions flagged in one benchmark) but a 12B model dismisses most of them, and a
"nothing happened" bug is hard for a screenshot judge to confirm.

**Interview Q&A**
1. *Your recall went down in the last benchmark: is the product worse?* No: the scored model and
   judge are the same small local model; one bug was found twice and dismissed by the judge. The
   per-bug table and the "correct but discarded" count show exactly where it was lost.
2. *Why keep a change that didn't raise recall?* The rule set in advance: keep it if the holdout
   doesn't drop and false alarms don't rise. It also produces evidence (expected vs. happened) a
   stronger judge can use next.
3. *What would you change next?* Verify "nothing happened" reports by comparing before and after
   the replayed action, and measure a stronger model (Sonnet reached 38% in run 3).

## Run 5: replay judges a change (`page_state.py`, `verify.py: verify_bug`, `reverify.py`, D80)

**What.** Replay used to end with one screenshot and ask the judge "is the bug visible?". Now it
records the page twice, just before the last action of the replay and after the page settles,
and the verdict rests on the difference. `StateRecorder` is attached to the page before it loads,
so it hears every request, dialog, new tab and console error. `capture()` reads the URL, visible
text lines, form values, totals, storage and cookie fingerprints, and arms a MutationObserver that
remembers text added to the page until the next capture (a toast that is gone two seconds later
still counts). `diff_states(before, after)` returns what appeared, disappeared, changed, was
sent or was shown, plus what it ignored as harmless.

**How a verdict is reached.**
1. Replay the steps; `before_last` fires right before the last acting step, once the page is
   quiet, and captures state + screenshot.
2. After the step, the page settles (network quiet, DOM quiet) and is captured again.
3. If the report claims "nothing happens", the action was on a control, and the diff is empty:
   confirmed, no model call, with a reason that says exactly what was measured.
4. Otherwise the judge gets the report, the diff summary (fenced as untrusted), the page text, and
   one picture with before on the left and after on the right.

**Harmless changes.** A line whose only change is a time or date is paired with its twin and
ignored; spinner words ("Loading…", "Saving...") and "updated 3 seconds ago" stamps are ignored;
a GET the page was already sending, or sends repeatedly, is polling. Totals are never paired
away: "Total: $12" → "Total: $24" only changes digits, but it is the change that matters.

**Privacy.** Passwords are never read (the field shows `••••`), storage and cookies are kept as
12-character SHA-256 fingerprints so the diff can say "changed" without the value, request URLs
lose their query strings, and the summary goes through the login scrubber and `redact`.

**Weak spots.** "Expected a change" is approximated by "the element is a control"; a button that
legitimately does nothing visible (a "copy link" button that only writes to the clipboard) would
be confirmed as dead. The no-effect classifier is a regular expression on the report's wording.
Since D135 it reads the title, and the longer actual text only for unambiguous phrases: "showed
no confirmation" at the end of a report about duplicate bookings had dismissed planted bug 5.
Changes outside the page (an email sent by the server) are invisible unless a request shows them.

**Interview Q&A**
1. *Why not just give the model two screenshots?* A picture can't prove absence: a request, a
   storage write or a toast that vanished in 300 ms are invisible in both. A measured diff is
   evidence; the picture is context.
2. *Couldn't this confirm false alarms, e.g. "clicking the logo does nothing"?* Only actions on
   controls are confirmed by measurement, and only when nothing at all changed; a logo link that
   navigates changes the URL. Non-controls and anything with a change still go to the judge.
3. *How do you keep a ticking clock from making every dead button look alive?* Normalise times
   and dates out of changed lines and pair twins, drop spinner text, and treat repeated or
   pre-existing GETs as polling; each has a test with a page that does exactly that.

## Run 5: the reviewer tier and list → detail (`agent/reviewer.py`, `agent/loop.py: _review_flag`, `execute.py: _review_candidates`, `agent/lists.py`, D81, D82)

**What.** Two models with two jobs. The explorer (cheap, local) drives the browser for every step,
as before. The reviewer (stronger, any provider, `REVIEWER_PROVIDER` / `REVIEWER_MODEL`) is
called only (1) when the expected-vs-actual check flags a step and (2) once per report the
explorer filed, after the loop. It decides "bug or not" and writes the report.

**How.** In the loop, `_compare` computes the flags as in run 4; with a reviewer it calls
`review_mismatch` immediately, with the step's action, expectation, what happened, why it was
flagged, the page text (fenced) and a screenshot. A "bug" becomes a `BugReport` with
`reported_at = step + 1` (replay repeats the flagged step) and `evidence.reviewer` = the model;
a "no" is stored in `result.dismissed` with `reviewer:` in front. The explorer sees one line
("the reviewer filed a bug: …" or "reviewer: not a bug (…)") and goes on: the run-4 gate that
made it resolve the mismatch first is off, because the explorer is no longer the judge.
After the loop, `_review_candidates` asks `review_candidate` about each explorer report as text:
keep and rewrite, or drop. Every reviewer call is logged as a `review` step and summed into
`runs.reviewer_*`; its cost is charged to the run's budget at once.

**List → detail.** `ListTracker.see` finds lists on each observed page (≥ 2 same-site links under
one parent ending in an id); `visit` marks a list opened when a URL under its parent is shown;
`reminder()` adds "LISTS WITH NO ITEM OPENED YET" to the observation. Charter item 9 says why:
open one item and check it shows the item you opened.

**Why this split.** The 12B explorer is good at getting places and bad at judging what it sees.
Judgement is needed at a few steps per run, so a frontier model there costs little, and a local
model elsewhere keeps exploration cheap. Every reviewer token is recorded separately, so the
price of better judgement is a measured number.

**Weak spots.** The reviewer sees one moment, not the whole session; a mismatch only exists if
the explorer wrote an expectation; the text-only final review can't look at the page. With two
local models on a 16 GB Mac, Ollama swaps them in and out of memory for each review.

**Interview Q&A**
1. *Why not just use the big model for everything?* Cost and latency: ~40 decisions per run vs.
   a handful of judgements. The tiered run records explorer and reviewer cost separately, so the
   trade-off is measured, not assumed.
2. *Why remove the "resolve the mismatch first" gate when there's a reviewer?* The gate existed
   to force the explorer to judge; with a reviewer the explorer isn't the judge any more, and
   blocking it would only waste its steps.
3. *How do you stop the list rule from being a hint for your own demo?* It is derived from link
   structure (a parent path with id-like children), names no site or bug, and a test asserts the
   charter contains no site-specific words.

## Run 5: a database that enforces its own rules (migrations `20261112110000`–`130000`, `lib/tenant-db.ts`, `lib/system-db.ts`, `worker/db/tenant.py`, D83, D84)

**What.** Three login roles, none a superuser: `ata_owner` owns the schema; `ata_web` and
`ata_worker` are the apps. The apps are members of `app_tenant`, the role the run-4 policies apply
to, so without `app.workspace_id` set they see no tenant rows at all. The web app's every query
goes through `tenantDb(ctx)` or `inTenant(ctx, fn)`: a transaction that sets the workspace, the
acting user and audit context, then `SET LOCAL ROLE app_tenant`. The worker claims a run with a
database function and from then on its session is tied to the run's workspace (an `after_begin`
listener does the same two statements). Rules moved into Postgres: the audit log and `updated_at`
as triggers, triage carry-forward as a trigger on `bugs`, `claim_next_run`, `consume_quota`,
`apply_retention` as functions, a per-target history view and a materialized leaderboard, and
CHECK constraints.

**Justified bypasses.** A few things must happen before the workspace is known: sign-in reads a
user by email (a read-only policy), an API key or share token is looked up by its hash or value,
an invitation moves a user between workspaces, metrics count everything. Each is a narrow
SECURITY DEFINER function owned by `ata_owner`, with a fixed `search_path` and EXECUTE for one
role, returning the minimum (usually an id and a workspace).

**How it's tested.** The worker's database tests switch roles with `SET LOCAL ROLE`; the web tests
log in as `ata_web` for real; the worker's background jobs are tested logged in as `ata_worker`.
Each app role is shown to see nothing without a workspace, only its workspace with one, unable
to write into another, unable to edit the audit log or switch RLS off.

**Weak spots.** RLS trusts the app to set the right workspace: it stops a forgotten WHERE, not a
compromised app. Operator commands use the admin connection. The materialized view is refreshed
synchronously, fine at a few writes a day, wrong at thousands.

**Interview Q&A**
1. *Why move the audit log into a trigger?* So every writer is audited (an operator with psql, a
   future service, a bug that forgets the call); the app supplies only the context (who, which
   IP) through transaction settings.
2. *What does SECURITY DEFINER risk and how do you contain it?* It runs as its owner, past RLS.
   Each one does one thing, sets `search_path` so a caller can't plant objects, returns the
   minimum, and only one role may execute it.
3. *Why does the worker see only one workspace when it's trusted?* Least privilege: a bug in run
   code (or a prompt-injected agent that somehow reached SQL) can't touch other customers' data.

## Run 5: plans and usage (`20261112140000_plans_usage`, `lib/usage.ts`, `app/settings/usage`, `app/admin/usage`, `worker/admin.py`, D85)

**What.** `plans` (runs per month, steps per run, allowed providers, seats, retention) with every
workspace on one; `usage_events`, one row per finished run written by a trigger, with the
explorer's and the reviewer's tokens and cost apart. `consume_quota` enforces runs, providers and
the step cap; `accept_invitation` enforces seats; `apply_retention` caps retention by plan. A
usage page per workspace and an admin view across workspaces (platform admins, set from the CLI).

**Why in the database.** A billing record that the app could forget or double-write isn't a
billing record. The trigger fires once per run at its final status; the unique run id makes a
second insert impossible; the apps can't change or delete events.

**Interview Q&A**
1. *How do you stop a burst of API calls from exceeding the plan?* `consume_quota` locks the
   workspace row; the run is inserted in the same transaction; concurrent starts serialise.
2. *Why record explorer and reviewer cost apart?* The tiered agent's whole case is "a strong
   model only where it matters": its price must be visible on its own.
3. *What's missing for real billing?* A payment provider: ROADMAP.md lists the five pieces.

## Run 5: first-run experience (`lib/onboarding.ts`, `components/getting-started.tsx`, `e2e/first-run.e2e.ts`)

**What.** A new workspace sees "Getting started" on the dashboard: workspace (done at sign-up),
choose what to test (verify a domain or use the demo shop), pick a model (the server's by
default), start a run, read the report. Each step's state comes from the database; the card goes
away once the first report exists. The unverified-domain error says where to verify. A dev-only
"create a test account" stands in for an email sign-up, so an e2e test covers the whole path as a
brand-new team.

**Interview Q&A**
1. *Why compute onboarding from data instead of storing "steps done"?* Nothing to keep in sync:
   a verified domain or a finished run is the truth.
2. *Why a dev-only sign-up?* E2E needs a fresh team; email needs SMTP. It's off in production
   like the demo account.
3. *What did writing the e2e test find?* Concurrent first sign-ins raced on the unique email;
   the fake model's script was shared between runs; the dev demo account would hit Free's limits.

## Run 6: claude-cli runs made measurable (`llm/claude_cli.py: usage_from_cli, _check_answer`, `llm/pricing.py`, `execute.py: over_budget`, `benchmark.py: check_pinned_models, stop_reason, estimated_cost`, D88)

**What.** Claude through the `claude` command line (the owner's Pro plan, no API key) now
1. runs pinned model IDs (`CLAUDE_CLI_MODEL`, `CLAUDE_CLI_CHEAP_MODEL`; a reviewer on claude-cli
   uses `REVIEWER_MODEL`), and a benchmark refuses an alias like "sonnet" before queuing anything;
2. records, per call, the model the CLI itself reports (`modelUsage → canonicalModel`) and all four
   token types: uncached input, output, cache reads, cache writes (and which writes were 1-hour);
3. stores an **API-equivalent cost estimate** per step, run and reviewer share, next to the
   charged cost (still $0), and spends budgets in it: `MAX_RUN_COST_USD` per run,
   `BENCH_MAX_COST_USD` per benchmark;
4. stops for good on a usage limit, or on the first call paid from usage credits: a latch in the
   process refuses every later claude-cli call, the run fails, the benchmark stops its queued runs
   and saves what finished, marked incomplete (off the leaderboard).

The benchmark prints and stores estimated cost per run and per verified planted bug, and the
benchmark page shows them, always labelled "est.".

**How the estimate is computed.** `usage_from_cli` reads `modelUsage` (one entry per model a call
used: a screenshot call can use two turns) and prices each entry with `pricing.py`. The one real
Haiku call recorded as a fixture showed the CLI writes its prompt cache with a 1-hour TTL, which
costs 2× the input price instead of 1.25×; with that line in the price table our number equals
the CLI's own `total_cost_usd` for that call (a test checks it). If they ever differ by more than
1%, a warning says `pricing.py` is out of date.

**Why.** Run 3's best result said "sonnet": an alias that moves to whatever model is newest, so the
row didn't say which model ran, and its $0 cost said nothing about what a customer would pay on
the API. A budget measured in charges also never stops a flat-rate run: a looping Sonnet run would
spend the owner's weekly limit and then their credits.

**Weak spots.** The estimate assumes the API would see the same tokens the CLI sends; the API
path (`ClaudeClient`) builds its own prompt and caching, so real API cost will differ somewhat.
The usage-limit fixture is synthetic (recording one would spend the limit), so the detector keys
on several signals (`is_error` with limit text, HTTP 429, a failing exit whose output mentions the
limit, `fallback_credit`). Samples are small: 3 shop runs and 2 holdout runs per benchmark.

**Interview Q&A**
1. *Why record the model the provider reports instead of the one you asked for?* What you ask for
   and what runs can differ (aliases, fallbacks, a CLI that routes a sub-task to a smaller model).
   A measurement is only as good as its label.
2. *Your Claude calls cost $0. Why have a cost budget at all?* The $0 is a flat-rate plan, not a
   free model. The estimate is the price a customer would pay, which is what the product has to
   be priced on; and the budget is the only thing that stops a runaway loop from draining the plan.
3. *How do you make sure a rate limit doesn't turn into a retry storm?* A process-wide latch: the
   first limit answer sets it, every later call (any client, the reviewer too) is refused before
   the CLI starts, the loop doesn't treat it as an ordinary model error, and the benchmark stops
   its queue and saves what finished.

## Run 7: testing against a team's own requirements (`worker/specs.py`, `worker/spec_store.py`, `lib/target-specs.ts`, migration `20261116110000_specs`, D94)

**What.** A team adds its requirements per target (Markdown or text: user stories, acceptance
criteria) on the target's Specs tab or through `/api/v1`. Before a run on that target, the worker
splits each changed spec at its headings, embeds the pieces with a local model (`nomic-embed-text`
through Ollama) and stores them with pgvector. On every page, the agent's observation gets the
2–3 pieces closest to that page, fenced as untrusted reference text, and a line telling it to
cite a broken requirement by its label ([S2]). The citation is stored with the finding, shown on
the bug card ("Breaks your spec Booking › Dates"), and given to the replay judge.

**How retrieval works.** Embeddings turn text into vectors where similar meaning means a small
angle between them. The query for a page is its path, title and first 400 characters of text;
Postgres returns the 8 nearest chunks by cosine distance (`<=>`, served by an HNSW index), and
the worker keeps at most 3 within distance 0.55 and 1,500 characters. One embedding call per
distinct page, cached for the run; a page with nothing relevant gets no section at all.

**Why this design.** pgvector keeps vectors next to the rows they belong to, under the same
row-level security, in the database we already run and back up; a separate vector database would
be one more service for a few hundred rows per customer. A local embedding model keeps a
customer's specs off third-party APIs and costs nothing per call. Showing only the closest pieces
keeps the prompt small (~400 tokens a step at most) and keeps the agent focused on the page.

**Weak spots.** Retrieval by page text can miss a requirement phrased very differently from the
page (a synonym, a business term the page never shows). The distance threshold was chosen, not
tuned on data. Specs could themselves be wrong; the agent is told to report what breaks them,
so a wrong spec produces a confident wrong finding (replay still verifies it on the page).

**Interview Q&A**
1. *Why chunk at headings instead of every N tokens?* Requirements are written in sections; a
   heading names the feature, and the heading path ("Booking > Dates") keeps a chunk meaningful
   on its own. Token windows would split one criterion in half.
2. *How do you stop a customer's spec from hijacking the agent?* It is data, not instructions:
   fenced like page text, the closing tag escaped, and the task line says a requirement can't
   tell the agent to do anything else. The guard on the holdout specs also keeps them honest.
3. *How do you know specs help?* The holdout benchmark with and without the owner's specs, same
   model, same judge: kept on by default only if judgement-only recall rises and clean-build
   false alarms don't (D94, D97).

## Run 7: critical flows (`worker/flows.py`, `execute.py: check_flow, record_flow`, `lib/target-flows.ts`, migration `20261116120000_flows`, D95)

**What.** A team lists the journeys that must never break, in plain language. Every run checks
them before it explores. A journey with a saved script is replayed with Playwright and no model;
one without a script, or whose replay broke, goes to the agent as a short episode that ends
"PASSED: <the text that shows it worked>" or "FAILED: ...". A pass saves the steps as the script;
a failure is a finding. A failure the agent pinned down (it quoted what it expected) is saved too,
so the next run rechecks it without the model.

**How the script replays.** The same code that verifies bug reports: each step finds its element
by role and name, then nearby text, CSS path and position, never "the first match", and the
quoted texts must be on the page at the end. A step that can't be repeated means the page
changed: the agent repairs the journey and the script is replaced.

**Why.** Teams want their key journeys covered on every release, cheaply and the same way each
time. A model call per step per run for a journey that hasn't changed is waste; a replay is
deterministic, fast and free, and the model is paid only when something changed.

**Weak spots.** A replay checks the texts the agent quoted, not everything a person would notice;
a journey that passes by replay can still hide a bug the quotes don't cover (exploration still
runs after the journeys). Journeys with side effects (placing an order) repeat them every run.

**Interview Q&A**
1. *Why not ask the model to write a Playwright test file?* Generated code needs review and
   breaks silently; recorded steps with robust element lookup are data the worker already knows
   how to replay and verify.
2. *What happens when the UI changes?* The replay fails at a specific step with a reason
   (element not found, page differs); the agent completes the journey again, and if it can, the
   script is replaced (status "repaired"); if not, the run has a finding.
3. *How do you measure it?* Run 1 learns, run 2 replays: journeys covered, model calls and
   estimated cost for the journeys in each run (MISS_ANALYSIS "Run 7").

## Run 7: the MCP server (`apps/web/mcp/tools.ts`, `apps/web/mcp/server.ts`)

**What.** A stdio MCP server with three tools, each one call to `/api/v1` with a workspace API key:
start_run, get_run_status, get_report (JSON or JUnit). Claude Code, Cursor or any MCP client can
start a test of a staging URL and read the findings without leaving the editor.

**How.** MCP over stdio is JSON-RPC 2.0, one message per line. The server answers `initialize`
(negotiating a protocol version both sides know), `tools/list` and `tools/call`; notifications
get no reply; stdout carries only protocol messages, logs go to stderr. An API refusal (a quota,
an unverified domain) comes back as a tool result with `isError`, which the model can read and
act on, not as a protocol error.

**Why no SDK.** Three methods. A dependency-free file is easy to read in full, has nothing to
patch, and runs with Node 24's built-in TypeScript support.

**Interview Q&A**
1. *Why wrap the public API instead of the database?* The API already enforces keys, quotas,
   rate limits and domain verification; the MCP server can't do anything a CI script couldn't.
2. *How is the key protected?* It comes from the environment, goes only in the Authorization
   header, and is never written to stdout or stderr (a test checks it isn't echoed).
3. *What does a tool error look like to the model?* `isError: true` with the API's status and
   message, so it can say "verify the domain first" instead of failing silently.

## Run 8: key safety before the first API call (`llm/claude_cli.py: cli_environment, outside_repo`, `tests/test_claude_cli_env.py`, D99)

**What.** Two credentials can make the `claude` CLI bill an API key instead of the owner's Pro
plan: `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN`. The worker may hold the key (API runs need
it), so every `claude -p` subprocess now gets the worker's environment without those two. A
guard test fails if any tracked file holds a real-looking key, and `scripts/cli_billing_check.py`
proved it on the real CLI: with the key in the parent's environment, the CLI's own `init` event
said `apiKeySource: "none"` (the subscription login).

**How.** `subprocess.run(..., env=cli_environment())`, where `cli_environment()` copies
`os.environ` minus the two names. The test that matters starts a real `/usr/bin/env` through
`run_cli` with both variables set in the parent and checks they're absent in the child.

**Why a deny-list, not an allow-list.** The CLI needs variables we don't control (its config
folder, proxy settings, locale). Removing exactly the two credentials fixes exactly the risk.

**Weak spots.** A future credential variable (a new auth method) would need adding. The check
reads the CLI's self-report; there's no billing API call to confirm it from the other side.

**Interview Q&A**
1. *How did you verify the fix without spending money?* A real subprocess test for the
   environment, plus one subscription-billed CLI call whose `init` event names the credential
   source. A control call with the key would have cost API credit to prove documented behaviour.
2. *Why wasn't this a bug before?* pydantic-settings reads `.env` without exporting it, so the
   key wasn't in `os.environ`. Anything that exports `.env` (a dotenv loader, `set -a`) would
   have silently switched billing.
3. *How do you check git history for a leaked key without printing it?* Compare in a script and
   print only counts and booleans; keep the comparison inside the process.

## Run 8: the Claude API path, first real calls (`llm/claude.py`, `scripts/api_smoke.py`, `scripts/api_spend.py`, D100)

**What.** `ClaudeClient` had never made a call. Run 8's smoke run (12 steps on the shop) checked
the three things that can only be checked live: tool use returns a valid call every step,
prompt caching reads the cached prefix from the second call on, and the recorded cost equals
the token counts at list price. Then one Haiku benchmark through the API.

**How.** The tool definitions (the last one marked `cache_control`) and the system prompt form
a byte-stable prefix; only the observation and screenshot change per step, so ~70% of a run's
input tokens are cache reads at a tenth of the price. `api_spend.py` sums `runs.cost_usd` where
the provider is `claude`: the app's own records are the budget's source of truth, and
`api_smoke.py` refuses to start a run whose cap could push the total past the budget.

**Why the API is ~6× cheaper than the CLI estimate.** The CLI estimate prices Claude Code's own
calls: its large system prompt, written to a 1-hour cache at 2× the input price. Our client
sends only our prompt and caches it for 5 minutes at 1.25×. Same model, same benchmark, about
$0.016 a run instead of ~$0.10.

**Weak spots.** One benchmark (7 runs). Haiku 5.5 has no server-side refusal fallback, so a
refused step is just a step without an action. Prices come from a cached table in `pricing.py`.

**Interview Q&A**
1. *How do you know caching works?* `cache_read_input_tokens` > 0 on every call after the first;
   if it's 0, something in the prefix changes per call (a timestamp, unsorted JSON).
2. *Why record cost per step instead of reading the bill?* The run needs it live, to stop at its
   budget, and per step it shows where the money goes.
3. *Why was the CLI estimate so far off?* It priced a different program's calls (Claude Code's
   prompt and cache settings), not ours.

## Run 8: failing journeys are rechecked (`flows.py: recheck_reason, counted_replay`, `execute.py: check_flow`, D101)

**What.** A journey that failed was replayed every run and found failing again for free. That
also kept a *wrong* failure forever. Now the agent gets a failing journey again every 3rd run,
or as soon as the replay's result changes; the measurement saw it happen on run 4.

**How.** The saved script counts replay-only runs (`replays_since_agent`) and keeps the last
replay's result text (`last_replay`). No schema change: it's part of the script JSON.

**Interview Q&A**
1. *Why not recheck every run?* Then replaying a known failure would cost a model episode each
   time, which is what replay exists to avoid.
2. *Why "result changed" as a trigger?* A different missing check means the page changed; the
   saved expectation may no longer be the right one.
3. *What if the recheck fails without quoting an expectation?* The old script stays, with its
   count reset, so the next recheck is three runs later.

## Run 8: confidence intervals (`worker/stats.py`, `benchmark.py: score, intervals_from_details`, `scripts/intervals.py`, `lib/benchmark.ts: aiRecallInterval`)

**What.** Every recall now comes with two 95% intervals: Wilson over bug×run slots and a
bootstrap over runs. They are printed by `bench`, stored with each result, shown on the
leaderboard, and `scripts/intervals.py` computes them for older results and pooled ones.

**How.** Wilson's interval is the score-test interval for a proportion: it stays inside [0, 1]
and behaves at k = 0 and small n, where the textbook normal interval doesn't. The bootstrap
resamples whole runs (2,000 times, fixed seed) and takes the 2.5th and 97.5th percentiles of the
mean per-run recall, so a run that explored badly counts as one unit.

**Why both.** Slots aren't independent (one good run finds several bugs), so Wilson is the
optimistic one; the bootstrap keeps runs together but needs 8+ runs to mean much.

**Weak spots.** "Intervals overlap → within noise" is a conservative reading, not a test.
Slots of very different difficulty (bug 9 found almost always, bug 12 never) violate the equal-p
assumption behind Wilson.

**Interview Q&A**
1. *Why not just report the mean?* With 8 slots, one bug moves the number 12 points; without an
   interval a reader can't tell that from a real change.
2. *When would you use a significance test?* Comparing two setups on the same bugs and many
   runs: a paired test per bug (McNemar-style) would use the pairing that overlapping intervals
   ignore.
3. *Why a fixed bootstrap seed?* The same runs must always print the same interval, or a rerun
   of the scoring would look like a change.

## Run 8: the real-world benchmark (`apps/realworld/`: `bugs.json`, `realworld.py`, `checks.py`, `measure.py`, `docs/REAL_WORLD.md`, D102, D103)

**What.** A benchmark of real bugs that users reported in open-source apps (IT-Tools,
react-admin's demo), each run at the commit just before its fix, on this Mac only. Per bug: the
issue, the reporter's words, the fix commit, a start page and a rule for "did the run do the
trigger".

**How.** `realworld.py setup` makes a blobless clone per app and one git worktree per bug at the
fix's first parent, installs with the app's own lockfile and starts the dev server on the bug's
port in its own process group (stopped by that PID). `checks.py` reproduces each bug with a short
Playwright script first; two that didn't reproduce were dropped. `measure.py` queues interactive
runs in a separate workspace, lets the agent run with no hint, then scores each run with the
benchmark's own matcher (replay, then the pinned judge) against the one known bug: found,
reached-not-reported, or never reached. Every step is saved, so "reached" can be checked by hand.

**Why.** Planted bugs are written by the same person who tunes the agent; real bugs aren't. The
first result (0 of 18, interval 0–18%) is much lower than the demo apps' 40–62%, and the per-run
steps say why: the agent often got to the bug and didn't report it.

**Weak spots.** 18 runs over 6 bugs in two apps; the automatic reached rule
over-counts (12 vs 6 by hand); the start page helps; the strict judge rejects a same-root-cause
report with a different symptom; claude-cli must never read this folder or the clones
(`outside_repo` refuses both, tested).

**Interview Q&A**
1. *Why run the app at the fix's parent commit instead of the latest release?* The bug is known
   to exist there and the fix commit tells you exactly what changed, so "found" can be judged
   against something concrete; at the latest release it may be fixed or changed.
2. *Your agent scores 40–62% on your demos and 0% here. Which number is true?* Both, for different
   questions. The demo number measures the agent on bugs like the ones it was tuned on; the
   real-world number (with a wide interval) says how it generalises. The gap and the step logs
   are the useful part: they point at "reached but didn't report", which the demos hid.
3. *How do you keep the agent from cheating with the answer key?* The key and the clones (whose
   history holds the fixes) are outside the agent's reach: claude-cli runs in a temp folder and
   `outside_repo` refuses the repo and the clones' folder before every call; a guard test fails if
   a bug title or app name appears in the agent's prompt or tools; the browser can't leave the
   app's local URL.

## Run 9: deep mode (`worker/deep/`: `tools.py`, `toolbox.py`, `checklist.py`, `prompt.py`, `harness.py`, `scripted.py`, `sdk_driver.py`, `measure.py`, `run.py`; D111–D117)

**What.** A second agent engine, chosen per run (`engine = 'deep'`), built for quality first:
a strong model (Sonnet 5.5 by default, Opus 5.5 per run) drives a real browser with general tools
(screenshots it sees, JavaScript to measure, the page source and scripts, console and network
since a mark, our deterministic checks), maps the app, writes a test plan from a generic QA
checklist, works through it at three viewports, and re-checks each candidate before reporting
it. Every finding is then verified in a fresh browser; what can't be checked is kept apart as
`unverified`. The current loop stays the default and unchanged.

**How.** Four layers, each testable without a model:
- *Toolbox* (`toolbox.py`): one function per tool on the Playwright page, behind the current
  loop's safety rules (look-only passive mode, the deny list also for Enter on a destructive
  control, no card numbers, no navigation off the target, a return when a script leaves).
  JavaScript runs in a measure-only window (data-sending requests blocked, DOM changes reported).
  Every call records an `Action` with what replay needs.
- *Harness* (`harness.py`): numbers every call as a step, keeps the phase (map → plan → execute →
  review), gates the process tools (no plan before a map; a plan must cover every checklist area
  and layout at every viewport; a report needs a flagged candidate, a re-check after it, a
  self-review and a way to verify it, measured by the harness itself), enforces the step and
  time budgets, stops when no progress is made, pauses on a usage limit, and saves the coverage
  after every call.
- *Drivers*: `ScriptedDriver` plays the model from a list of calls (tests, `LLM_PROVIDER=fake`
  with `DEEP_SCRIPT`); `SdkDriver` runs Claude through the Claude Agent SDK, whose CLI is locked
  down to our tools only (no built-ins, no other MCP servers, no settings, a folder outside the
  repo). The SDK is async and Playwright's sync API isn't thread-safe, so the SDK runs in a
  background thread and every harness call is handed to the main thread through a queue.
- *Run* (`run.py`): the crawl and deterministic checks first (as for the loop), then the harness
  in a guarded browser context, every step, finding, coverage update and turn's usage written to
  the database as it happens, then verification (`execute.verify_and_dedupe`, `measure.py`).
  Console errors, uncaught exceptions and failed requests the page logged while the agent worked
  become deterministic findings, as they do for the loop (D121): the toolbox files them per page
  around every call (not during the model's own `evaluate_js`), and `save_runtime_findings` runs
  the crawl's `findings_from_pages` over them, skipping titles the run already has.

**Why.** Run 8 measured that a stronger model doesn't help inside the current loop (D104): the
limits are the harness's (40 steps, mostly text, one fixed tool per step, no measuring, no plan).
Deep mode removes those limits and keeps what makes it a product: safety rules, verification,
evidence, and a benchmark to compare the two engines on.

**Weak spots.** A deep run costs far more than a loop run (quality first, D111; the customer's
own key). A measuring snippet can still change the page (told, not prevented). A resumed run
starts the browser fresh and must rebuild state (a cart, a sign-in); the errors logged before
the pause are saved as findings at the pause (checked in run 10). The keyboard probe's
results are evidence but not replayed steps. The SDK's transport protocol is internal, so the
fake CLI in the tests can break on an SDK upgrade (the version is pinned). Measured since: 78% of
the shop's judgement bugs, 4 of 4 on the holdout, 5 of 6 real bugs, on very few runs
(`docs/BENCHMARKS.md`, `docs/REAL_WORLD.md`).

**Interview Q&A**
1. *Why enforce the process in code instead of the prompt?* Prompts are advice; models skip
   parts of a charter when a run gets long (MISS_ANALYSIS). Gates make coverage checkable (every
   area planned, every item ticked, screenshots at every viewport) and make evidence trustworthy:
   a measurement in a report is what the harness measured, not what the model says it saw.
2. *How do you verify a bug that was found with JavaScript, not by clicking?* The report stores
   the snippet, the setup steps, the URL and the viewport, and what the harness measured. A fresh
   browser at the same size replays the setup, runs the same snippet and compares (rounding only).
   Same → confirmed; different → dismissed with both values; can't repeat the setup → unverified,
   kept apart and never counted.
3. *The SDK passes the whole environment to its CLI. How do you keep the API key out on the
   login path?* `options.env` can only add variables, so the CLI is started through a small
   wrapper script that unsets the API credentials before it starts; a test runs the wrapper and
   checks the key isn't in the environment it passes on.

## Run 10: the owner's matcher rules (`benchmark.py: MATCH_SYSTEM, ask_judge, bug_page_match, match_report`, `rescore.py`, `main.py: rescore-all`, D122, D124)

**What.** The benchmark's judge now applies three written rules, and says which one it used:
(a) *describes*: the report clearly describes the planted bug, even if it also complains about
something else; (b) *same cause*: a different symptom counts when one fix to the planted bug would
clearly fix it too; (c) a different bug that only shares the page doesn't count. One more rule
needs no model: a deterministic finding on a planted broken link's target page (axe on bug 3's
404 page, a failed request to it) is that bug. `worker rescore-all` re-matches every saved result
and real-world row with these rules and writes what changed.

**How.** `MATCH_SYSTEM` spells out the rules and asks for `{"match", "rule", "reason"}`; a match
with a missing or unknown rule is recorded as "describes", a non-match has no rule. bugs.json may
give a bug a `cause` (the real-world bugs, written from the fix commit) so the judge can apply
rule b, and a `link_target` (bug 3: `/return-policy`) for the no-model rule, which runs first and
saves a judge call. The re-score scores each result against the bugs.json of its own commit (bug
13 didn't exist before run 4), so only the matching moves; for every decision that changed, it
asks the *old* prompt once more: if the old prompt now gives the new answer too, the change is the
judge's own noise, not the rules.

**Why.** The owner owns matching (D122). Two real cases forced the rules: IT-5's matched report
bundled the real bug with a design complaint, and IT-1's `ABC → NaN` had the same fix as the
planted `IVX → 4` but was judged "no". Bug 3's 404 page kept costing precision with findings
that were the broken link seen again.

**Weak spots.** "One fix clearly solves both" is a judgement the local judge makes from a
sentence about the cause; without a `cause` it guesses from the description. Rule b can make the
judge more generous everywhere, not only where it should; the re-score's "judge noise" check
separates noise from the rules but not a good rule-b match from a loose one, so changed decisions
are listed for a hand check. Rule b was tightened after the first re-score (D130): the same kind
of problem on another element, page or feature isn't the same cause, and the judge must name the
one fix. That removed the real-world loose match (IT-5) but not the holdout's guest-name overflow,
where the judge names a generic fix ("make text wrap"); rule-b matches stay hand-checked. The no-model rule only knows broken links; another kind of bug with
its own "symptom page" would need its own field.

**Interview Q&A**
1. *Why ask the judge which rule it used?* It makes a match auditable: a "same_cause" match is the
   one to spot-check, a "describes" match rarely needs it. It also lets the re-score table say why
   a number moved.
2. *Why re-score against the bugs.json of each result's commit?* Otherwise adding bug 13 in run 4
   would change every older recall, and the table would blame the matcher for a denominator change.
3. *How do you tell a rule change from judge noise?* Ask the old prompt the same question today.
   If it now agrees with the new answer, the rules didn't cause the change; the judge just
   answered differently this time.

## Run 10: passive API checks (`api_watch.py`, `findings.py: _slow_api, _api_bodies, _cors, _failed_requests`, `deep/toolbox.py: api_responses`, `agent/loop.py: api_lines`, D127–D129)

**What.** While a run clicks through an app, the app calls its own API. Every same-site fetch,
XHR or page load is recorded (status, time, content type, what its body shows), and turned into
deterministic findings: slow endpoints, stack traces and raw database errors in responses, secrets
in responses, other people's email addresses while signed out, and CORS failures, each once per
problem across pages. A 401 while signed out is no longer a finding. The model also sees the API's
answers, to notice when the page shows something else.

**How.** `browser.listen` attaches `api_watch.watch_api` to the page: on `requestfinished`, a
same-site request of type fetch, xhr or document becomes an `ApiCall`. Its duration is Playwright's
request timing; its body is read once (text types, up to 256 KB), scanned by `scan_body` (regexes
for the *shape* of a trace or a secret, and decoded JSON strings, because a trace usually sits in
an `"error"` field), and dropped. The crawl, the loop and deep mode file the calls per page, and
`findings_from_pages(pages, signed_in)` groups them: by endpoint (`endpoint_of` folds numeric,
UUID and long hex segments into `:id`), by problem kind, by blocked origin.

**Why.** It costs no steps and no model calls, and API problems often show before the screen does
(the shop's bug 2 is a 500 behind a polite "We couldn't load your orders"). Grouping matters as much
as detecting: the holdout's one broken endpoint used to be three findings.

**Weak spots.** "Same-site" is the page's origin, so an API on `api.example.com` isn't watched. The
secret and trace patterns are a list: a framework with an unusual trace format slips through. The
email rule can fire on a public staff page. Timing includes our safety proxy, so a slow proxy
makes the app look slow (the 3 s line leaves room). On the demo apps the checks add no false alarm,
but those apps make few API calls, so their real-world rate is unmeasured.

**Interview Q&A**
1. *Why not store the bodies and check later?* They're full of user data and can be large; the
   checks need only a few regexes and a short excerpt, so the body is scanned in place and dropped.
2. *Why is a 401 while signed out not a bug, but a 401 while signed in is?* Signed out, "401 on
   /api/me" is how most apps say "not logged in". Signed in, it means the session broke.
3. *Why is "the API says 24, the page says 12" not a deterministic finding?* There's no general
   rule that maps a JSON field to formatted page text (currency, rounding, fields hidden on
   purpose). The model gets both and decides; verification then checks its report.


## After benchmark v4: the action under test, and every replay plan kept (`verify.py: action_under_test, is_recheck, verify_bug`, `execute.py: replay_indexes, _replay_bug`, `reverify.py`, D132)

**What.** Benchmark v4's deep shop run found planted bug 8 ("Save changes does nothing") and
verification threw it away. Three things went wrong, and each is fixed:
1. **The wrong action was compared.** The report's steps were: open the profile, type a name,
   Save, re-open the profile. The judge compares the page before and after the *last* action,
   which was the re-open, so it saw "after Save" next to "after reload" and nothing wrong.
   Now steps that only reload or re-open the page they were taken on, at the end, are a
   **re-check**: the action under test is the one before them (Save).
2. **The fallback replays were the loop's.** They repeat every action up to where the report was
   filed. The loop files a report right after the bug; deep mode files them in batches, here 190
   steps later, so the fallbacks ended on an unrelated navigation. A deep report's fallbacks now
   end at its own last step.
3. **Only the last plan's reason was kept**, so the dismissal described that navigation, and why
   the report's own steps failed was lost. Every plan's verdict is now stored on the bug
   (`evidence.replay_plans`) and returned by `reverify`.

**How the re-check works.** Replay captures the page three times: before the action, after it
(just before the re-check), and at the end. The action is measured from the first to the second,
so the "does nothing" measurement still applies: bug 8 is confirmed without a model call. The
judge also gets what the re-check changed, and a third panel in the picture. Both comparisons
matter: for "the cart is emptied on reload" (add to cart, reload), comparing from before the
click to after the reload would show an empty cart twice and hide the bug.

**Both engines.** The re-check rule is in `verify_bug`, so the loop's reports get it too (the
owner's choice). The keyboard probe's replay is unchanged (it doesn't pass `before_recheck`).

**Weak spots.** "The same page" means the same normalised URL: a re-check that goes through
another page (home, then back to /profile) is still treated as the action. A report that is
*about* a reload ("the page breaks when reloaded") with an action before it now has that action
measured, and the reload only shown as the re-check; the judge still sees both. Correct but
deliberate behaviour now verifies too (benchmark v4's "placed order is not recorded", B4): the
verifier says whether the behaviour shows, not whether it was intended.

**Interview Q&A**
1. *Why not let the model say which step to compare?* It would change what deep mode is asked
   for, and a model's step list is already the least reliable part of a report. A rule on the
   recorded steps is checkable and works for both engines.
2. *Why keep the reload at all instead of cutting it?* It is evidence: "the name is gone after a
   reload" is what proves a lost save, and a lost cart is only visible across the reload.
3. *How do you know the fix works on real data?* `reverify 7856c07c --status dismissed --judge`
   with the local judge ($0): bug 8's own steps now compare the Save click and are confirmed by
   measurement; a new deep run measures it in the benchmark.

## After benchmark v4: measurements fall back like replay, and replay waits for the right element (`verify.py: _candidates`, `execute.py: measure_plans`, D134)

**What.** Deep mode verifies many findings by re-running its measuring snippet in a fresh
browser after repeating the "setup steps" the model named. Two things made that fail on real
bugs: the model's setup can leave a step out (signing in), and replay could type into the wrong
field right after a client-side navigation. Now a measurement tries the model's setup first and
then the same fallback plans replay uses (every step up to its last setup step), keeping each
plan's verdict; and replay's wait only accepts a CSS-path match of the recorded role.

**Why the race happened.** A single-page app changes the URL first and draws the next page a
moment later. Replay waits until "something matching the element" is on the page; the CSS path
`main input` matched the product page's quantity field, still on screen, so the wait ended,
the label lookup ("Discount code") failed, and the CSS fallback chose the quantity field.

**Weak spots.** The full fallback can repeat hundreds of steps (slow, and side effects such as a
second order are repeated). A role-less recorded element still waits on any CSS match.

**Interview Q&A**
1. *Why not require the role in the CSS fallback as well?* Our recorded roles sometimes differ
   from the browser's; the fallback is what rescues those steps. Only the wait was wrong.
2. *Why try the model's setup first if it can be incomplete?* It is short and fast, and usually
   right; the fallback only runs when it doesn't confirm.
3. *How was it checked on real data without saving anything?* The three reports were verified
   again inside a database transaction that was rolled back.

## After benchmark v4: the judge sees what was replayed (`verify.py: steps_summary, VERIFY_SYSTEM`, D136)

**What.** Verification's judge decides whether a replay shows the reported bug. It used to see
the report, what the last action changed, and the page; it didn't see which steps were replayed,
so a report that described the wrong premise ("the suite I booked shows the wrong name", when
the steps booked the Garden Room) looked confirmed. Now the prompt lists the replayed steps with
the page each was taken on, and the judge is told to trust the steps over the report's account.

**How the list is chosen.** Only steps that act on the page (not screenshots or dismissals), the
last 15, keeping their numbers; for every page in that window, the earlier step that led to it is
kept too, because a URL like `/rooms/1` says nothing without the click on "Garden Room". Typed
values are left out: they can be personal data, and the action and its page are what tells.

**Weak spots.** A weaker judge ignores the rule (gemma4:12b still confirmed the false alarm;
Haiku 5.5 didn't). A premise that only the typed values show (the wrong amount typed) isn't
visible, because typed values are left out.

**Interview Q&A**
1. *Why not just trust the replay's final page?* The page can match the report's symptom while
   the premise is wrong: the list did show "Garden Room", which is exactly what the report said
   was wrong.
2. *Why keep an early step out of the window?* It names the page the later steps happen on.
3. *How was it checked?* On the real false alarm and on a control run of four real bugs, with
   the model that verifies in real runs.

## Missed bug classes: read-only mode and who a blocked request belongs to (`safety/read_only.py`, `safety/network.py: NetworkGuard.refuses_send, note_refused, caused`, `browser.py: listen(ours=)`, D139)

**What.** A per-run option, "live site: never send data" (`runs.read_only`, a dashboard checkbox
for interactive and deep tests, `read_only` in API v1 and the MCP tool). Every browser context
the run opens (the crawl, the agent, the keyboard probes, verification, re-verification) refuses
every method but GET, HEAD and OPTIONS, never connects a WebSocket and blocks service workers.
Signing in is the one send allowed. Each refusal is recorded (page, method, URL); pages carry
them as `read_only_blocked`, the run summary lists them, and the run page shows them.

**Attribution.** Chrome reports our abort as `net::ERR_BLOCKED_BY_CLIENT`, with `.Inspector`
added when the block comes from the debugging protocol (our routes): the old exact-match filter
missed that and also hid every such failure, ours or not. Now a failed request is ours only if
its failure starts with that text AND the guard aborted that exact method and URL. Everything
else stays the site's finding: a 401 GET next to a refused POST is still reported. The agents
are told: the loop gets an event line, deep mode a note on the tool result and "NOT SENT
(blocked by Shakedown, not the site)" in its network log, so a form that seems to do nothing
isn't filed as the site's bug.

**How.** A context route (`install_read_only`) aborts with "blockedbyclient" and records it; a
WebSocket route never calls `connect_to_server` (closing it would hold up page loads);
`service_workers="block"` is set when the context opens, because a worker's requests skip
routes. Deep mode's toolbox has its own page route, which runs first: it now calls
`route.fallback()` (not `continue_()`, which would skip the context's route), and its
measurement blocks are marked as ours too.

**Weak spots.** A "Failed to fetch" console error has no URL, so it stays the site's even when
our refusal caused it. Verification replays run read-only too, so a bug that needs a submit
can't be reproduced. A session the site refreshes with a POST is refused, so a long run may be
signed out (the loop re-signs in, which is allowed). WebSocket refusals have no page URL.

**Interview Q&A**
1. *Why not block in the safety proxy?* HTTPS traffic is a tunnel there: the proxy sees a host,
   not a method. The browser's own route sees every request, method included.
2. *Why must the guard have aborted the exact method and URL?* "Blocked by client" alone could be
   anything in the page's world; matching our own record means we never hide a site failure.
3. *Why let signing in through?* The owner gave us the account for that, and every other test
   needs it; the window is only the sign-in itself (`allow_sending`).

## Missed bug classes: every click watched, controls that do nothing (`dead_clicks.py: ClickWatch, AgentClickWatch, scroll_like_a_visitor, visible_point, recheck_candidates`, `findings.py: _dead_controls`, D138, D140)

**What.** Two ways a click goes nowhere. D138: a call to action that works at the top of the page
and is dead once scrolled (something lies on top of it). D140: a link or button that does
nothing at all. The start page's CTAs are clicked in a matrix (top, middle, near the bottom; the
run's width and a phone); every click the agents make on a link or button is watched the same
way, and one that did nothing is re-clicked on a fresh load after the run before it becomes a
medium finding.

**How.** `ClickWatch` is a context manager around one click: before it, a script in the page
starts a MutationObserver, a focus listener, a scroll listener, wraps `history.pushState` and
`replaceState`, and notes the page's readable text; Python listens for requests, dialogs, new
tabs and downloads. `wait()` polls every 100 ms for up to 2 s and stops at the first effect.
The matrix scrolls with `page.mouse.wheel` in 200 px steps, because a hide-on-scroll header
reacts to the direction of many small scrolls; `scrollTo` jumps. `visible_point` checks that
the element is fully on the screen, that nothing around it is hidden or faded, and what
`elementFromPoint` finds at its centre. When a header has slid away, the matrix scrolls up
300 px and tries again, as a visitor would.

**What the matrix may press (D152).** The matrix looks before it presses. It moves the mouse to the
link, waits 100 ms (a card's "Quick add" often shows only under the pointer), asks the browser what
is there now, and presses only the link itself or another link that passes the same rules (same
site, not on the deny list). A button, a field, a frame or anything with a click handler of its
own, on top of the link or inside it, is never pressed, and the trial gives no verdict. Something
inert on top (planted bug 15's `<span>`) isn't pressed either: a click there can't reach the link,
which is the finding. Before, the matrix pressed whatever was there, a cookie banner's "Accept"
included.

A page can't ask the browser which elements listen for clicks, so `NOTE_HANDLERS_JS` runs before
the page's own scripts, in the matrix's pages only, and notes every element that
`addEventListener` gets a click or press listener for. React registers one listener at the root,
so its handlers are read from the element's props.

**Why a recheck.** A click can do nothing for good reasons the agent created: "Show more" with
nothing left, a form already saved, a slow handler. Clicking again on a fresh load of the page
separates those from a control that is dead by construction. Only rechecked candidates count.

**The same control, not the same place (D153).** A CSS path says where a control is ("the first
button in main"), and a page can put another one there on the next load. So the candidate also
keeps what it is (`IDENTITY_JS`: its type, text, labels and where it leads; an icon button's markup).
The recheck compares it right before the press; if it differs, nothing is pressed and the candidate
is dropped. The matrix does the same: it collects the links on one load and presses them on others.

**Weak spots.** Effects we can't see (clipboard, audio, canvas) look dead; a page that changes
by itself (a carousel) makes every click look alive; controls inside state the fresh load lacks
(an open modal) are dropped, and so are controls whose text or address changes on every load; the loop's flow agents aren't rechecked.

**Interview Q&A**
1. *Why a real mouse click at the centre instead of Playwright's `click()`?* Playwright waits
   and scrolls until the element can take the click, so a covered or scrolled-away control
   looks fine. A visitor clicks where they see it.
2. *Why watch the readable text as well as the DOM?* A menu shown by `:hover` or
   `:focus-within` changes no DOM node; `innerText` skips hidden content, so it changes.
3. *Why medium and not high?* Some things that look clickable are decoration. When a control
   works at the top and dies once scrolled, it's certainly meant to work: that stays high.
4. *Why no verdict when a button covers the link?* Pressing it could accept cookies or delete
   something, and passive mode promises not to. Without pressing it we don't know what a visitor
   gets, and guessing "dead" would be a false alarm.

## Missed bug classes: where a click lands (`dead_clicks.py: CLICK_POINT_JS, POINT_JS`, `deep/toolbox.py: COVERED_JS`, D143)

**What.** The point a visitor's click is aimed at. An element's box is the rectangle around all
of it; a link whose text wraps onto a second line has a box as wide as both lines, and the
box's centre can be on the words around the link. Clicking there misses the link.

**How.** `CLICK_POINT_JS` tries the box's centre, then the centre of each line box
(`el.getClientRects()` gives one rectangle per line of an inline element), and keeps the first
point where `document.elementFromPoint` finds the element or something inside it. If none
does, something really lies on top, and the box's centre is reported with what is there. The
matrix (`POINT_JS`), the agent watch and deep mode's cover check (`COVERED_JS`) all use it.

**Why.** Before, a wrapped link counted as "not reached" and was skipped: never a false alarm,
but every dead wrapped link was a miss, and deep mode refused to click it. Playwright's own
click aims at the first line box, so this also makes the watch look where the click lands.

**Weak spots.** An element covered on every line box but not entirely (a badge on one corner)
is clicked at the first free line centre, which may not be where a visitor clicks; a link
split by a `<br>` inside a flex box can have line boxes outside its visible area.

**Interview Q&A**
1. *What's the difference between `getBoundingClientRect` and `getClientRects`?* The first is
   one rectangle around everything; the second is one per box fragment, a line each for
   wrapped inline text.
2. *Why not try many points inside the box?* The gaps between line boxes are exactly the
   misses; the line boxes are the parts of the element a visitor can see and click.
3. *Why keep the box's centre first?* For blocks (most buttons) it's the natural point, and a
   cover over it (planted bug 15) must still be found.

## Missed bug classes: evidence that shows the bug, replay that restores conditions (`evidence.py`, `verify.py: restore_scroll, click_like_a_visitor, type_like_a_visitor, _conditions`, `findings.py: _with_screenshots`, `deep/run.py: DbRecorder._screenshot_for`, `lib/triage.ts: compareRuns`, D144)

**What.** Two halves of "can a person believe this finding?". B1: the screenshot attached to a
finding is taken where the problem was seen, with the element outlined. B2: before replay judges
an agent's report, it puts the page back the way the agent had it: scrolled to the same place,
the click landing where a visitor's would, the text typed key by key.

**How.** `evidence_shot` takes a screenshot of the screen and draws rectangles on the image with
Pillow (red: the element; orange, a little further out: what lies on top). The click matrix calls
it after a click that did nothing; a page visit calls it for the first element of each
accessibility rule and layout problem; deep mode's toolbox calls it after every action and the
recorder keeps the last 80 in memory, saving one only when a report needs it. In replay, deep
mode's recorded `scroll_y` is restored with `scroll_like_a_visitor` before the "before" state is
captured; the action under test goes through `click_like_a_visitor` (the D143 point, a real mouse
click, a cover without a role of its own takes the click, a link or button on top is "couldn't
reach"); typing uses `press_sequentially`; `_conditions` adds what the page-state diff can't see
(where the click landed, a box left shifted).

**Why.** A finding with a picture of the wrong place costs the reader more than no picture. A
replay that scrolls by jumping and clicks with Playwright's retries tests a different page than
the visitor saw: the D138 bug class could never be reproduced that way. And a replay that never
reached the element knows nothing about the bug, so it must not tell the team "fixed".

**Weak spots.** A picture is one screen; only the last 80 deep actions are pictured for late
reports; the loop's steps carry no scroll position (only A8 may change the loop), so its replays
start at the top of each page as before.

**Interview Q&A**
1. *Why draw the outline on the image instead of on the page?* Changing the DOM triggers the
   page's own MutationObservers and our click watch; a screenshot is a copy we can mark freely.
2. *Why click the cover when it has no role, but refuse when it's a button?* A visitor's click
   lands on whatever is on top; that's the bug. A button on top could be anything (a cookie
   banner's "Accept"), and clicking it would test a different action.
3. *Why does "couldn't reach" matter for the run comparison?* "Fixed since the previous run" is
   a claim to the team; a replay that never got to the element can't support it.

## Missed bug classes: stale deploys (`static_probe.py: probe_static, html_may_outlive_a_deploy, is_hashed`, `findings.py: _stale_deploys`, D145)

**What.** After a deploy, a browser that kept the old HTML asks for scripts that no longer
exist. If the server's single-page-app fallback answers that request with the HTML page (200),
the browser tries to run HTML as JavaScript and the page stays blank. The probe asks for a file
that can't exist next to the start page's own scripts and reads how the HTML is cached.

**How.** One fresh page: `ASSETS_JS` lists same-origin `<script src>` and stylesheet URLs;
`folders` keeps up to three distinct folders; `FETCH_JS` requests `shakedown-missing-<random>`
in each with `fetch(..., {cache: 'no-store'})` from inside the page (so the run's network guard
and read-only mode apply) and reads status and Content-Type. `HTML_CACHE_JS` re-fetches the
page itself for its Cache-Control. `_stale_deploys` turns a 200 `text/html` answer into a
finding; high when `html_may_outlive_a_deploy` and a hashed bundle is loaded.

**Why from inside the page.** A request from Python would skip the guard; a fetch from the
page is a same-origin GET the guard already understands.

**Weak spots.** One page's folders; servers that answer 200 with something other than HTML; a
dev server's fallback is reported too (the holdout's clean build: the owner decides whether a
hashed bundle must be in the folder).

**Interview Q&A**
1. *Why does a missing file returning 200 break a page?* The browser asked for JavaScript and got
   HTML; the parser fails on `<`, the app never starts.
2. *Why does HTML caching matter?* Hashed bundles are safe to cache forever only if the HTML that
   names them is always fresh; a cached HTML page points at files the next deploy deletes.
3. *Why read Cache-Control with a second fetch?* A revisit is often a 304 Not Modified, which
   doesn't repeat Cache-Control; a `no-store` fetch gets the full 200 headers.

## Missed bug classes: API efficiency and data exposure (`api_efficiency.py: IdleWatch, polled, duplicates, endpoint_key`, `api_watch.py: internal_fields`, `findings.py: _polling, _duplicate_requests, _internal_fields`, D146)

**What.** Three questions about a site's API traffic that no single answer shows. Does an open
page keep downloading something large while nobody uses it? Does one page load ask for the
same thing several times? Does a signed-out visitor's browser receive fields that look
internal?

**How.** `IdleWatch` opens the start page, notes each same-site GET (time since the page
settled, bytes on the wire), and is read back after the other post-crawl checks; `polled`
groups by `endpoint_key` (path plus query names) and keeps groups with a repeat at least 5 s
after load, interval = median gap. `duplicates` runs on each crawl visit's `ApiCall`s, grouped
by URL and body hash. `internal_fields` walks a JSON answer's keys, splits each into words and
looks for commission, override, cost, margin, admin, internal.

**Why these thresholds.** 100 KB per poll is where an open tab costs real data (36 MB an hour at
15 s); three duplicates, because React's development mode doubles effects; low severity and a
question for internal fields, because a key name can't tell intent.

**Weak spots.** Only the start page is watched, for 40 s; harmless keys like marginTop match.

**Interview Q&A**
1. *Why measure bytes on the wire rather than the body?* Compression: the data plan and the
   server pay for what is transferred.
2. *Why does the idle watch overlap with the CTA matrix?* Playwright handles events while other
   calls run, so the idle tab keeps recording while the matrix clicks in other tabs.
3. *Why only signed-out runs for internal fields?* A signed-in user's own data, even "admin"
   flags, is meant for them; the question is what any visitor receives.

## Missed bug classes: content vs UI consistency (`browser.py: NAV_LINKS_JS, _read_links`, `findings.py: _link_targets, _names_target`, `deep/checklist.py`, D147)

**What.** Pages that say one thing and do another: a menu label that leads elsewhere, an option
the text promises but the control doesn't offer, a list and a map that disagree after a search.
The first is checked for free; the others are techniques in deep mode's checklist.

**How.** `NAV_LINKS_JS` returns each visible link in the header, navigation and footer with its
label, target and whether it's the logo, plus the page's main heading. `_link_targets` compares,
per area: a non-home label pointing at "/" that doesn't name the home page (`_names_target`: the
label's words fall within the target's title or heading), and several labels for one target.

**Why a rule and a technique.** A label leading home is mechanical to see; whether "EUR" in a
paragraph should be in a dropdown needs reading the page, which the agent does.

**Weak spots.** Bilingual menus, synonyms, menus made of buttons.

**Interview Q&A**
1. *Why is the logo exempt?* Logo plus "Home" to "/" is the most common pattern on the web.
2. *Why compare with the target's heading?* It's what the page calls itself; a link that uses the
   same words names it.
3. *Why only header, navigation and footer?* That's where labels act as signposts; links in body
   text often point home on purpose ("back to the shop").

## Missed bug classes: localisation (`localisation.py: PAGE_TEXT_JS, pair_key, language, english_like`, `findings.py: _localisation, _site_names`, D148)

**What.** A page and its translation, compared: English text left in the translation, an English
title or description, text cut off only in the translation (longer words), English toasts.

**How.** Every crawl visit stores a `PageText`. `pair_key` removes the language from the URL, so
`/orders?lang=KA` pairs with `/orders?lang=EN`; `language` reads `<html lang>` or the URL.
`english_like` keeps the check from flagging names and codes: a text counts only if it's Latin
letters and at least half its words are common interface words.

**Why selectors for cut-off text.** The same button in two languages has the same place in the
page; if it fits in English and has an ellipsis in Georgian, the translation broke it.

**Weak spots.** Language in a cookie (no URL to pair); Latin-script languages; the word list.

**Interview Q&A**
1. *Why not translate the English text to check?* An identical string on both pages is already
   proof it wasn't translated; no model or dictionary needed.
2. *How does it avoid flagging the brand name?* Names aren't common words, and the parts of the
   English title around its separator (usually the site's name) are skipped.
3. *Why are toasts checked without a pair?* An error toast appears on a specific action or URL;
   the English page may never show it, but English text in a Georgian toast is enough.

## Missed bug classes: inputs that ignore typing (`typed_value.py: field_value, refused, refused_by_error`, `agent/loop.py: _execute`, `deep/toolbox.py: _type`, D149)

**What.** After the agent types into a field, it's told when the field didn't take it: the value
is what it was before, or the field can't be edited at all.

**How.** Read the value before `fill`, read it again after the page settles. Same value and not
the typed text: a note in the tool result. A `fill` error mentioning "not editable" or "disabled":
an error that says so.

**Why the agent decides.** A field that ignores typing until something else is chosen can be a
bug (no hint) or intended (a step order); the agent sees the page and can tell.

**Weak spots.** A value dropped later (on blur); fields whose value lives elsewhere (custom
widgets with no `value`).

**Interview Q&A**
1. *Why compare with the value before typing, not with the typed text?* Pages format input
   ("1,250.00", "555 123 4"); only "nothing changed" is a sure sign.
2. *Why tell the model rather than report a bug?* Intent: a disabled amount before choosing a
   currency may be correct; the agent judges the page.
3. *Why is this an agent-loop change?* It changes what the model reads after each typing step,
   which can change what it does next; that is measured on the benchmarks before it stays.

## Missed bug classes: interaction hazards (`hazards.py: probe_scroll_traps, probe_covered_controls`, `findings.py: _scroll_traps, _covered_controls`, D150)

**What.** Two things a visitor's hand runs into. A map that grabs the mouse wheel, so scrolling
the page stops while the pointer is over it. A floating button that sits on a link at every
scroll position on a phone, so the link can't be tapped.

**How.** For traps: put each map, canvas or frame in the middle of the screen, move the mouse
there, turn the wheel, and see whether `scrollY` (or the element's own scroll) moved. For covers:
scroll through the page at phone width; at each position, for each control fully on screen, ask
`elementFromPoint` at its centre and check whether that element sits in a fixed or sticky layer.
Only a control that's never clear is reported.

**Why "never clear".** Sticky headers cover links all the time while scrolling; a visitor scrolls
a little and taps. A control covered at every position is the one nobody can reach.

**Weak spots.** Maps not named as such; states like an open menu; `scrollTo` instead of the wheel.

**Interview Q&A**
1. *Why turn the wheel instead of checking for a wheel listener?* A listener can be passive or
   call preventDefault only sometimes; what matters is whether the page moved.
2. *Why only phone width for covered controls?* Floating chat buttons and cookie bars are sized
   for phones, where they take a large share of the screen.
3. *How is a picture made of the problem?* The page is scrolled back to the last covered position
   and the screen is pictured with the control and the cover outlined.

## Missed bug classes: the focus and the charter (`focus.py: parse_focus, guidance, focus_reason`, `deep/sdk_driver.py: system_prompt`, `deep/toolbox.py: _activation_reason`, `deep/checklist.py`, D151)

**What.** A team's focus text ("never log in", "read-only") read as rules: the forbidden thing is
the final send, not the screen. Deep mode now gets the focus at all (it didn't), with a
paragraph on how to read it, and its toolbox refuses only the final control.

**How.** `parse_focus` looks for a negation followed, within five words, by one of seven actions;
"read-only" forbids all of them. `guidance` is appended to deep mode's system prompt.
`focus_reason` runs after the deny list on every activation: links pass, a form's submit and
buttons named for a forbidden action are refused with a reason that says what is still allowed.

**Why enforce as well as instruct.** An instruction alone made the agent avoid whole screens; a
hard stop at the final button lets it explore freely, because it knows where the line is.

**Weak spots.** English only; oddly named final buttons; the loop doesn't have it yet.

**Interview Q&A**
1. *Why is a link never refused by the focus?* Opening a screen sends nothing; the forms behind
   it are where validation bugs live.
2. *How does read-only interact with this?* Read-only (D139) refuses every send at the network;
   the focus makes the agent not even press the final button, and tells it why a form might
   seem dead.
3. *Why a regex parser instead of a model?* It's $0, deterministic and testable; the phrases
   teams use for this are few.
