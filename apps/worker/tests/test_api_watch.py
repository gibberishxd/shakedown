"""Run 10, step 6: what an API response body shows (pure parts of worker/api_watch.py)."""

import json

from worker.api_watch import endpoint_of, json_excerpt, scan_body


def kinds(text: str) -> list[str]:
    return [p["kind"] for p in scan_body(text)]


# --- stack traces and raw errors -----------------------------------------------------------------


def test_a_python_traceback_is_a_stack_trace():
    body = 'Traceback (most recent call last):\n  File "/app/views.py", line 12, in get\nKeyError'
    assert kinds(body) == ["stack-trace"]


def test_a_node_stack_is_a_stack_trace():
    body = "TypeError: x is undefined\n    at getUser (/srv/app/users.js:41:13)\n    at next"
    assert kinds(body) == ["stack-trace"]


def test_a_java_stack_is_a_stack_trace():
    body = "java.lang.NullPointerException\n\tat com.shop.Cart.total(Cart.java:88)"
    assert kinds(body) == ["stack-trace"]


def test_a_php_fatal_error_and_raw_sql_errors_count():
    assert kinds("PHP Fatal error: Uncaught Error in /var/www/a.php on line 3") == ["stack-trace"]
    assert kinds('{"error": "SQLSTATE[42S22]: Column not found"}') == ["sql-error"]
    assert kinds("ORA-00942: table or view does not exist") == ["sql-error"]


def test_a_trace_inside_a_json_string_counts():
    body = json.dumps({"error": 'Traceback (most recent call last):\n  File "/a.py", line 1'})
    assert kinds(body) == ["stack-trace"]


def test_words_about_errors_are_not_a_trace():
    text = "Our blog: how to read a stack trace, and what a Traceback tells you."
    assert kinds(text) == []
    assert kinds('{"error": "Not found"}') == []


# --- secrets -------------------------------------------------------------------------------------


def test_a_password_field_with_a_value_is_a_secret():
    body = json.dumps({"user": {"email": "a@b.co", "password": "hunter22"}})
    problems = scan_body(body)
    assert [p["kind"] for p in problems] == ["secret"]
    assert "hunter22" not in problems[0]["detail"]  # never stored


def test_an_empty_password_field_is_not_a_secret():
    assert kinds(json.dumps({"password": "", "password_required": True})) == []


def test_password_hashes_and_keys_are_secrets():
    assert kinds('{"hash": "$2b$10$abcdefghijklmnopqrstuuJ0Gkq8V1yZ3xQ7hZ9pYwq1kQ3xS2dE"}') == [
        "secret"
    ]
    assert kinds("-----BEGIN RSA PRIVATE KEY-----\nMIIE") == ["secret"]
    assert kinds('{"k": "AKIAIOSFODNN7EXAMPLE"}') == ["secret"]
    assert kinds('{"k": "sk_live_' + "a" * 24 + '"}') == ["secret"]


def test_a_login_token_is_not_a_secret():
    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2lnbmF0dXJlLXNpZ25hdHVyZQ"
    assert kinds(json.dumps({"token": jwt, "publishable": "pk_live_" + "b" * 24})) == []


# --- other people's email addresses --------------------------------------------------------------


def test_five_distinct_emails_are_counted():
    body = json.dumps([{"email": f"user{i}@example.com"} for i in range(6)])
    problems = scan_body(body)
    assert problems == [{"kind": "emails", "detail": "6 email addresses", "count": 6}]


def test_a_few_emails_are_not():
    assert kinds(json.dumps({"me": "a@b.co", "support": "help@b.co"})) == []


# --- for the model: a short excerpt of a JSON body ------------------------------------------------


def test_the_excerpt_keeps_scalar_fields_in_order():
    body = json.dumps({"id": 7, "total": 24.0, "items": [{"name": "Mug", "qty": 2}], "ok": True})
    assert json_excerpt(body) == 'id=7, total=24.0, items[0].name="Mug", items[0].qty=2, ok=true'


def test_the_excerpt_is_short_and_redacted():
    body = json.dumps({"password": "hunter22", **{f"k{i}": i for i in range(50)}})
    text = json_excerpt(body, limit=80)
    assert "hunter22" not in text and len(text) <= 81


def test_no_excerpt_for_text_that_isnt_json():
    assert json_excerpt("<html>") is None


# --- endpoints -----------------------------------------------------------------------------------


def test_ids_are_folded_so_one_endpoint_is_one_endpoint():
    assert endpoint_of("GET", "http://a.test/api/orders/194?x=1") == "GET /api/orders/:id"
    assert endpoint_of("GET", "http://a.test/api/orders/195") == "GET /api/orders/:id"
    uuid = "3f2a8c1e-9b7d-4e6f-a1b2-c3d4e5f60718"
    assert endpoint_of("POST", f"http://a.test/api/u/{uuid}/save") == "POST /api/u/:id/save"
    assert endpoint_of("GET", "http://a.test/api/v2/profile") == "GET /api/v2/profile"


# --- the capture, in a real browser --------------------------------------------------------------


def test_a_visit_keeps_the_pages_api_calls(context, site_url):
    from worker.browser import visit_page

    result, _ = visit_page(context, f"{site_url}/api-calls.html")
    by_path = {call.url.split(site_url)[1]: call for call in result.api_calls}
    assert set(by_path) >= {"/api-calls.html", "/api/orders.json", "/api/broken.json"}
    orders = by_path["/api/orders.json"]
    assert (orders.method, orders.status, orders.resource_type) == ("GET", 200, "fetch")
    assert orders.duration_ms is not None and orders.duration_ms >= 0
    assert orders.excerpt == "orders[0].id=1001, orders[0].total=24.0, " + (
        'orders[0].owner="a@example.com", count=1'
    )
    assert [p["kind"] for p in by_path["/api/broken.json"].problems] == ["stack-trace"]
    assert by_path["/api-calls.html"].excerpt is None  # documents get no JSON excerpt
