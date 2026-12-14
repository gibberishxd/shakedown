"""A5: a run's summary lists each send read-only mode refused, once, with its first page."""

from worker.execute import MAX_READ_ONLY_LINES, summarize
from worker.report import PageResult


def page(url, *lines):
    return PageResult(url=url, status=200, read_only_blocked=list(lines))


def test_the_summary_lists_each_refused_send_once_with_its_first_page():
    crawl = [page("https://app.test/", "POST https://app.test/api/beacon")]
    agent = [page("https://app.test/profile", "POST https://app.test/api/beacon", "PUT /x")]
    summary = summarize(crawl, [], agent)
    assert summary["pages"] == 1  # the agent's pages aren't crawled pages
    assert summary["read_only_blocked"] == [
        {"request": "POST https://app.test/api/beacon", "page": "https://app.test/"},
        {"request": "PUT /x", "page": "https://app.test/profile"},
    ]


def test_nothing_refused_adds_nothing():
    assert "read_only_blocked" not in summarize([page("https://app.test/")], [])


def test_the_list_is_capped():
    lines = [f"POST /api/{n}" for n in range(MAX_READ_ONLY_LINES + 5)]
    summary = summarize([page("https://app.test/", *lines)], [])
    assert len(summary["read_only_blocked"]) == MAX_READ_ONLY_LINES
