"""Run 10, step 6: deterministic findings from the app's own API traffic (docs/RUN_PLAN_10.md)."""

from worker.findings import findings_from_pages
from worker.report import ApiCall, ConsoleError, FailedRequest, PageResult

SITE = "http://shop.test"


def page(path: str, **fields) -> PageResult:
    return PageResult(url=f"{SITE}{path}", status=200, **fields)


def call(path: str, method="GET", status=200, ms=50, kind="fetch", problems=None) -> ApiCall:
    return ApiCall(
        url=f"{SITE}{path}",
        method=method,
        resource_type=kind,
        status=status,
        duration_ms=ms,
        problems=problems or [],
    )


def titles(pages, signed_in=False) -> list[str]:
    return [b.title for b in findings_from_pages(pages, signed_in=signed_in)]


# --- 4xx: a 401 while signed out is how an app says "not logged in" ------------------------------


def test_a_401_on_an_api_call_while_signed_out_is_not_a_finding():
    failed = FailedRequest(url=f"{SITE}/api/me", method="GET", resource_type="fetch", status=401)
    assert titles([page("/", failed_requests=[failed])]) == []


def test_a_401_while_signed_in_still_is():
    failed = FailedRequest(url=f"{SITE}/api/me", method="GET", resource_type="fetch", status=401)
    assert titles([page("/", failed_requests=[failed])], signed_in=True) == [
        "GET /api/me fails with HTTP 401"
    ]


def test_other_4xx_and_5xx_are_unchanged():
    failed = [
        FailedRequest(url=f"{SITE}/api/cart", method="POST", resource_type="fetch", status=404),
        FailedRequest(url=f"{SITE}/api/profile", method="GET", resource_type="fetch", status=500),
    ]
    assert titles([page("/", failed_requests=failed)]) == [
        "POST /api/cart fails with HTTP 404",
        "GET /api/profile fails with HTTP 500",
    ]


# --- slow responses ------------------------------------------------------------------------------


def test_an_endpoint_slow_twice_is_a_finding_once_across_pages():
    pages = [
        page("/orders", api_calls=[call("/api/orders/194", ms=4200)]),
        page("/orders/2", api_calls=[call("/api/orders/195", ms=3600)]),
    ]
    bugs = findings_from_pages(pages)
    assert [b.title for b in bugs] == ["Slow API: GET /api/orders/:id takes up to 4.2 s"]
    assert bugs[0].severity == "low" and bugs[0].category == "performance"
    assert bugs[0].evidence["pages"] == [f"{SITE}/orders", f"{SITE}/orders/2"]


def test_one_slow_call_is_not_enough_unless_it_is_very_slow():
    assert titles([page("/", api_calls=[call("/api/a", ms=5000), call("/api/a", ms=80)])]) == []
    assert titles([page("/", api_calls=[call("/api/b", ms=12000)])]) == [
        "Slow API: GET /api/b takes up to 12.0 s"
    ]


def test_slow_documents_are_left_to_the_slow_page_check():
    calls = [call("/", kind="document", ms=4000), call("/", kind="document", ms=4000)]
    assert titles([page("/", api_calls=calls)]) == []


# --- what the bodies show ------------------------------------------------------------------------


TRACE = {"kind": "stack-trace", "detail": 'Traceback (most recent call last): File "/a.py"'}


def test_a_stack_trace_in_a_response_is_one_finding_per_endpoint():
    pages = [
        page("/a", api_calls=[call("/api/x", status=500, problems=[TRACE])]),
        page("/b", api_calls=[call("/api/x", status=500, problems=[TRACE])]),
    ]
    bugs = findings_from_pages(pages)
    assert [b.title for b in bugs] == ["API response exposes a stack trace: GET /api/x"]
    assert bugs[0].severity == "medium" and bugs[0].category == "security"


def test_a_secret_in_a_response_is_high():
    secret = {"kind": "secret", "detail": "a bcrypt password hash"}
    bugs = findings_from_pages([page("/", api_calls=[call("/api/users", problems=[secret])])])
    assert [(b.title, b.severity) for b in bugs] == [
        ("API response contains a bcrypt password hash: GET /api/users", "high")
    ]


def test_many_emails_count_only_while_signed_out():
    emails = {"kind": "emails", "detail": "12 email addresses", "count": 12}
    pages = [page("/", api_calls=[call("/api/customers", problems=[emails])])]
    assert titles(pages) == [
        "API response lists 12 email addresses while signed out: GET /api/customers"
    ]
    assert titles(pages, signed_in=True) == []  # an admin's customer list is supposed to


# --- CORS ----------------------------------------------------------------------------------------


CORS_TEXT = (
    "Access to fetch at 'https://api.other.test/v1/items' from origin 'http://shop.test' has been "
    "blocked by CORS policy: No 'Access-Control-Allow-Origin' header is present."
)


def test_a_cors_failure_is_one_finding_not_three():
    pages = [
        page(
            "/",
            console_errors=[ConsoleError(kind="console", text=CORS_TEXT)],
            failed_requests=[
                FailedRequest(
                    url="https://api.other.test/v1/items",
                    method="GET",
                    resource_type="fetch",
                    failure="net::ERR_FAILED",
                )
            ],
        ),
        page("/b", console_errors=[ConsoleError(kind="console", text=CORS_TEXT)]),
    ]
    bugs = findings_from_pages(pages)
    assert [b.title for b in bugs] == [
        "Cross-origin request blocked by CORS: https://api.other.test"
    ]
    assert bugs[0].severity == "high" and bugs[0].evidence["pages"] == [f"{SITE}/", f"{SITE}/b"]


def test_one_failing_endpoint_is_one_finding_whatever_its_query_or_id():
    failed = [
        FailedRequest(
            url=f"{SITE}/api/availability?room={r}", method="GET", resource_type="fetch", status=503
        )
        for r in (1, 2, 3)
    ]
    pages = [page(f"/rooms/{i}", failed_requests=[f]) for i, f in enumerate(failed, start=1)]
    bugs = findings_from_pages(pages)
    assert [b.title for b in bugs] == ["GET /api/availability fails with HTTP 503"]
    assert len(bugs[0].evidence["urls"]) == 3
    assert bugs[0].evidence["pages"] == [f"{SITE}/rooms/1", f"{SITE}/rooms/2", f"{SITE}/rooms/3"]


# --- OPEN_QUESTIONS 16: console warnings, once per problem ---------------------------------------


def warn(text: str) -> ConsoleError:
    return ConsoleError(kind="warning", text=text)


def test_the_same_warnings_on_many_pages_are_one_finding():
    shared = [warn("[intlify] Not found 'a.title' key"), warn("[intlify] Not found 'a.desc' key")]
    pages = [page(f"/tool-{i}", console_warnings=shared) for i in range(49)]
    bugs = findings_from_pages(pages)
    assert [b.title for b in bugs] == [
        "Console warnings: [intlify] Not found 'a.title' key (and 1 more)"
    ]
    assert len(bugs[0].evidence["pages"]) == 49
    assert len(bugs[0].evidence["console_warnings"]) == 2


def test_a_warning_on_other_pages_is_its_own_finding():
    pages = [
        page("/a", console_warnings=[warn("shared"), warn("only on a")]),
        page("/b", console_warnings=[warn("shared")]),
    ]
    assert sorted(b.title for b in findings_from_pages(pages)) == [
        "Console warning: only on a",
        "Console warning: shared",
    ]
