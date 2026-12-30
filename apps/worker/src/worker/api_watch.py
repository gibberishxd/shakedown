"""Passive API checks, the capture side (run 10, step 6; docs/RUN_PLAN_10.md).

A UI run already sees every request the app makes. For each same-site `fetch`, `xhr` or
`document` request, `watch_api` keeps an `ApiCall`: method, URL, status, duration, content type,
the problems its body shows, and (for the model) a short excerpt of a JSON body's scalar fields.
Bodies are read once, scanned and dropped; only redacted snippets and counts are kept.

The deterministic findings built from these calls are in findings.py; this module only observes.
"""

import hashlib
import json
import re
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page
from playwright.sync_api import Request as PlaywrightRequest

from worker.report import ApiCall
from worker.safety.secrets import redact
from worker.urls import is_same_site

API_TYPES = {"fetch", "xhr", "document"}
MAX_BODY_BYTES = 256_000  # bodies above this aren't read (a download, not an API answer)
TEXT_TYPES = ("json", "text/", "xml", "javascript", "html")
EXCERPT_CHARS = 240
MAX_CALLS = 300  # per page and step, so a polling page can't grow without bound

# --- stack traces and raw errors (the shape of a real trace, not the word) ------------------------
STACK_TRACES = [
    re.compile(r"Traceback \(most recent call last\):\s*\n\s*File \""),  # Python
    re.compile(r"\n\s+at [\w$.<>\[\] ]+ \(?[^\s()]+:\d+:\d+\)?"),  # JavaScript (Node, V8)
    re.compile(r"\n\s+at [\w$.]+\([\w$]+\.(java|kt|scala):\d+\)"),  # JVM
    re.compile(r"\n\s+at [\w.`<>]+\(.*\) in .+:line \d+"),  # .NET
    re.compile(r"(Fatal error|Parse error|Uncaught \w+): .{0,200}? in \S{1,300}\.php on line \d+"),
    # Ruby. A file path, bounded: an unbounded \S+ backtracked for minutes on a large compact
    # JSON answer (no spaces) and hung the crawl (A3, D146).
    re.compile(r"[\w./-]{1,300}\.rb:\d+:in `"),
    re.compile(r"Exception in thread \"[^\"]+\" [\w.]+(Exception|Error)"),
]
SQL_ERRORS = [
    re.compile(r"SQLSTATE\[?\w{5}"),
    re.compile(r"\bORA-\d{5}\b"),
    re.compile(r"\bPG::\w+Error\b"),
    re.compile(r"\bSequelize\w*Error\b"),
    re.compile(r"You have an error in your SQL syntax"),
    re.compile(r"\b(psycopg2|sqlite3|pymysql)\.\w*(Error|Exception)\b"),
]

# --- secrets that never belong in a browser response ---------------------------------------------
PASSWORD_FIELD = re.compile(
    r'"(password|passwd|pwd|password_?hash|hashed_?password|passwordHash|pass_hash)"\s*:\s*"([^"]+)"',
    re.IGNORECASE,
)
MASKED = re.compile(r"^[*•x]+$", re.IGNORECASE)
SECRETS = [
    ("a bcrypt password hash", re.compile(r"\$2[aby]\$\d{2}\$[./A-Za-z0-9]{50,}")),
    ("an argon2 password hash", re.compile(r"\$argon2(id|i|d)\$")),
    ("an scrypt password hash", re.compile(r"\$scrypt\$")),
    ("a private key", re.compile(r"-----BEGIN ([A-Z]+ )?PRIVATE KEY-----")),
    ("an AWS access key", re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("a Stripe secret key", re.compile(r"\b(sk|rk)_live_[0-9a-zA-Z]{20,}\b")),
    ("a GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b")),
    ("a Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
]
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
MIN_EMAILS = 5
SENSITIVE_KEY = re.compile(r"pass|secret|token|key|auth|session|cookie|card|cvv|ssn", re.I)

# A3 (D146): field names that look internal in a public answer (worth confirming), split into
# words (camelCase, snake_case); "cost" next to one of PUBLIC_COSTS is a price a visitor sees.
INTERNAL_WORDS = {"commission", "override", "cost", "margin", "admin", "internal"}
PUBLIC_COSTS = {"shipping", "delivery", "postage", "total", "tax"}
MAX_INTERNAL_FIELDS = 8
WORDS = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+")


def internal_field(key: str) -> bool:
    words = {w.lower() for w in WORDS.findall(str(key))}
    if "cost" in words and words & PUBLIC_COSTS:
        words.discard("cost")
    return bool(words & INTERNAL_WORDS)


def internal_fields(text: str) -> list[str]:
    """Paths of a JSON body's internal-looking keys ("rates[].internal_margin"), each once."""
    try:
        data = json.loads(text)
    except ValueError:
        return []
    found: list[str] = []

    def walk(value, path: str) -> None:
        if len(found) >= MAX_INTERNAL_FIELDS:
            return
        if isinstance(value, dict):
            for key, item in value.items():
                here = f"{path}.{key}" if path else str(key)
                if internal_field(key) and here not in found:
                    found.append(here)
                walk(item, here)
        elif isinstance(value, list):
            for item in value[:20]:
                walk(item, f"{path}[]")

    walk(data, "")
    return found


ID_SEGMENT = re.compile(
    r"^(\d+|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{16,})$",
    re.IGNORECASE,
)


def scan_body(text: str) -> list[dict]:
    """The problems a response body shows: a stack trace, a raw SQL error, a secret, or many
    email addresses. Details never include the secret itself."""
    problems: list[dict] = []
    text = "\n".join([text, *_json_strings(text)])  # a trace is often inside a JSON string
    if any(p.search(text) for p in STACK_TRACES):
        problems.append({"kind": "stack-trace", "detail": _around(text, STACK_TRACES)})
    elif any(p.search(text) for p in SQL_ERRORS):
        problems.append({"kind": "sql-error", "detail": _around(text, SQL_ERRORS)})
    secrets = [
        f'a non-empty "{m.group(1)}" field'
        for m in PASSWORD_FIELD.finditer(text)
        if not MASKED.match(m.group(2))
    ]
    secrets += [name for name, pattern in SECRETS if pattern.search(text)]
    if secrets:
        problems.append({"kind": "secret", "detail": ", ".join(dict.fromkeys(secrets))})
    emails = {m.group(0).lower() for m in EMAIL.finditer(text)}
    if len(emails) >= MIN_EMAILS:
        problems.append(
            {"kind": "emails", "detail": f"{len(emails)} email addresses", "count": len(emails)}
        )
    return problems


def _json_strings(text: str) -> list[str]:
    """Every string value of a JSON body, decoded (its newlines are real again); [] otherwise."""
    try:
        data = json.loads(text)
    except ValueError:
        return []
    out: list[str] = []

    def walk(value) -> None:
        if isinstance(value, str):
            out.append(value)
        elif isinstance(value, dict):
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(data)
    return out


def _around(text: str, patterns: list[re.Pattern]) -> str:
    """The first matching line, shortened and redacted: enough to recognise the trace."""
    for pattern in patterns:
        match = pattern.search(text)
        if match:
            line = text[match.start() : match.end()].strip().splitlines()[0]
            return redact(line)[:160]
    return ""


def json_excerpt(text: str, limit: int = EXCERPT_CHARS) -> str | None:
    """A JSON body's scalar fields as `path=value`, in order, the first item of each list only,
    sensitive keys left out; None when the body isn't JSON. For the model to compare with the
    page (a response that contradicts the UI is a candidate, never a finding)."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    parts: list[str] = []

    def walk(value, path: str) -> None:
        if len(", ".join(parts)) > limit:
            return
        if isinstance(value, dict):
            for key, item in value.items():
                if SENSITIVE_KEY.search(str(key)):
                    continue
                walk(item, f"{path}.{key}" if path else str(key))
        elif isinstance(value, list):
            if value:
                walk(value[0], f"{path}[0]")
        else:
            parts.append(f"{path or 'value'}={json.dumps(value, ensure_ascii=False)}")

    walk(data, "")
    out = redact(", ".join(parts))
    return out if len(out) <= limit else out[:limit] + "…"


def endpoint_of(method: str, url: str) -> str:
    """`METHOD /path` with ids folded, so /api/orders/194 and /195 are one endpoint."""
    segments = [":id" if ID_SEGMENT.match(s) else s for s in urlsplit(url).path.split("/")]
    return f"{method} {'/'.join(segments) or '/'}"


def watch_api(page: Page, calls: list[ApiCall]) -> None:
    """Keep an ApiCall for every same-site fetch, xhr or document request the page finishes."""

    def on_finished(request: PlaywrightRequest) -> None:
        if request.resource_type not in API_TYPES or len(calls) >= MAX_CALLS:
            return
        if not is_same_site(request.url, page.url) and not is_same_site(page.url, request.url):
            return
        try:
            calls.append(_call(request))
        except PlaywrightError:
            return  # the page or context closed while the body was being read

    page.on("requestfinished", on_finished)


def _call(request: PlaywrightRequest) -> ApiCall:
    response = request.response()
    timing = request.timing or {}
    end = timing.get("responseEnd")
    call = ApiCall(
        url=redact(request.url),
        method=request.method,
        resource_type=request.resource_type,
        status=response.status if response else None,
        duration_ms=int(end) if isinstance(end, int | float) and end >= 0 else None,
    )
    if response is None:
        return call
    headers = response.headers
    call.content_type = (headers.get("content-type") or "").split(";")[0] or None
    size = int(headers.get("content-length") or 0)
    try:
        call.transfer_bytes = request.sizes().get("responseBodySize") or size or None
    except PlaywrightError:
        call.transfer_bytes = size or None
    readable = any(t in (call.content_type or "") for t in TEXT_TYPES)
    if readable and size <= MAX_BODY_BYTES and response.status not in (204, 304):
        body = response.body()
        call.transfer_bytes = call.transfer_bytes or len(body) or None
        call.body_hash = hashlib.sha1(body).hexdigest()[:16]
        text = body[:MAX_BODY_BYTES].decode("utf-8", errors="replace")
        call.problems = scan_body(text)
        if "json" in (call.content_type or "") and request.resource_type != "document":
            call.excerpt = json_excerpt(text)
            call.internal_fields = internal_fields(text)
    return call
