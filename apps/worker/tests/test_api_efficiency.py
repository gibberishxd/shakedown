"""A3 (D146): API efficiency and data exposure. A large answer polled while nobody touches the
page, the same GET several times per page load, internal-looking fields in a public answer."""

import pytest

from worker.api_efficiency import IdleWatch, duplicates, endpoint_key, polled
from worker.api_watch import internal_field, internal_fields
from worker.findings import findings_from_pages
from worker.report import ApiCall, PageResult


def _checks(bugs, check):
    return [b for b in bugs if b.evidence.get("check") == check]


def test_a_large_answer_polled_with_nobody_acting_is_a_finding(context, site_url):
    url = f"{site_url}/polling.html?poll"
    found = {p.endpoint: p for p in IdleWatch(context, url).finish(7)}
    rates, health = found["GET /gen/rates"], found["GET /gen/health"]
    assert rates.count >= 3 and 1.5 <= rates.interval_s <= 2.5 and rates.body_bytes > 100_000
    assert health.body_bytes < 100
    [bug] = _checks(findings_from_pages([PageResult(url=url, status=200, polling=[rates, health])]),
                    "polling")  # fmt: skip
    assert bug.severity == "medium"
    assert bug.title.startswith("GET /gen/rates is fetched every 2 s with nobody using the page")
    assert "per hour per open tab" in bug.title


def test_a_page_that_fetches_its_large_answer_once_is_quiet(context, site_url):
    url = f"{site_url}/polling.html"
    found = IdleWatch(context, url).finish(7)
    assert [p.endpoint for p in found] == ["GET /gen/health"]  # a tiny poll: not reported
    assert (
        _checks(findings_from_pages([PageResult(url=url, status=200, polling=found)]), "polling")
        == []
    )


def test_polling_needs_a_repeat_well_after_the_page_settled():
    seen = [(0.1, "GET /a", "u", 200_000), (0.4, "GET /a", "u", 200_000)]  # one burst at load
    assert polled(seen, 40) == []
    seen.append((30.4, "GET /a", "u", 200_000))
    [poll] = polled(seen, 40)
    assert poll.interval_s == 30.0 and poll.bytes_per_hour == 24_000_000


def test_cache_busters_dont_make_new_endpoints():
    assert endpoint_key("GET", "https://a.test/api/rates?t=1&lang=en") == "GET /api/rates?lang&t"
    assert endpoint_key("GET", "https://a.test/api/rates?t=2&lang=en") == "GET /api/rates?lang&t"


def test_a_crawl_finds_duplicate_requests_on_a_page_load(site_url, tmp_path, browser):
    from worker.config import Settings
    from worker.scan import passive_scan
    from worker.storage import LocalStorage

    settings = Settings(
        _env_file=None, dev_mode=True, data_dir=str(tmp_path), max_pages=1,
        demo_url=site_url, clean_demo_url=site_url, idle_watch_seconds=7,
    )  # fmt: skip
    report = passive_scan(
        f"{site_url}/polling.html?poll", settings, LocalStorage(tmp_path), "a3", browser=browser
    )
    [dup] = _checks(report.bugs, "duplicate-requests")
    assert dup.severity == "low" and dup.title.startswith("GET /gen/updates is requested 3 times")
    assert [b.severity for b in _checks(report.bugs, "polling")] == ["medium"]
    [exposed] = _checks(report.bugs, "internal-fields")
    assert exposed.severity == "low" and "worth confirming" in exposed.title
    assert exposed.evidence["fields"] == ["rates[].internal_margin", "rates[].commissionOverride"]

    quiet = passive_scan(
        f"{site_url}/polling.html", settings, LocalStorage(tmp_path), "a3b", browser=browser
    )
    assert _checks(quiet.bugs, "duplicate-requests") == [] and _checks(quiet.bugs, "polling") == []


def test_signed_in_answers_arent_called_public():
    call = ApiCall(url="https://a.test/api/me", method="GET", resource_type="fetch", status=200,
                   internal_fields=["admin"])  # fmt: skip
    page = PageResult(url="https://a.test/", status=200, api_calls=[call])
    assert _checks(findings_from_pages([page], signed_in=True), "internal-fields") == []
    assert len(_checks(findings_from_pages([page]), "internal-fields")) == 1


def test_an_admin_looking_path_is_worth_confirming():
    call = ApiCall(url="https://a.test/api/users-admin/list", method="GET", resource_type="fetch",
                   status=200)  # fmt: skip
    page = PageResult(url="https://a.test/", status=200, api_calls=[call])
    [bug] = _checks(findings_from_pages([page]), "internal-fields")
    assert bug.title.startswith("Public API answer from an admin-looking path")


@pytest.mark.parametrize(
    ("key", "internal"),
    [
        ("internal_margin", True),
        ("commissionOverride", True),
        ("costPrice", True),
        ("isAdmin", True),
        ("shipping_cost", False),
        ("totalCost", False),
        ("price", False),
        (
            "marginTop",
            True,
        ),  # a layout key in a JSON answer still reads as internal: low, a question
    ],
)
def test_internal_looking_keys(key, internal):
    assert internal_field(key) is internal


def test_internal_fields_lists_paths_once():
    body = '{"rates": [{"internal_margin": 1}, {"internal_margin": 2}], "admin": {"note": "x"}}'
    assert internal_fields(body) == ["rates[].internal_margin", "admin"]


def test_duplicates_need_the_same_answer_three_times():
    def call(h):
        return ApiCall(url="https://a.test/api/n", method="GET", resource_type="fetch", body_hash=h)

    assert duplicates([call("a"), call("a")]) == []  # React's development double effect
    assert [d.count for d in duplicates([call("a"), call("a"), call("a")])] == [3]
    assert duplicates([call("a"), call("b"), call("c")]) == []  # different answers: not a duplicate


def test_scanning_a_large_compact_json_answer_is_fast():
    # A3 found it: a 150 KB answer with no spaces (JSON.stringify's output) made the stack-trace
    # patterns' unbounded \S+ backtrack for minutes and hang the crawl.
    import json
    import time

    from worker.api_watch import scan_body

    rows = [{"pair": f"P{i}", "history": list(range(2000))} for i in range(10)]
    body = json.dumps({"rates": rows}, separators=(",", ":"))
    assert len(body) > 80_000
    started = time.monotonic()
    assert scan_body(body) == []
    assert time.monotonic() - started < 1.0
