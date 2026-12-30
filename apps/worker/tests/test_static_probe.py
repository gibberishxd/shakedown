"""A7 (D145): stale deploys. A missing file next to the page's own scripts answered with the
app's HTML page instead of a 404; high when the HTML page may outlive a deploy and loads hashed
bundles (after every deploy, pages browsers kept load blank)."""

import pytest

from worker.findings import findings_from_pages
from worker.report import PageResult, StaticProbe
from worker.static_probe import folders, html_may_outlive_a_deploy, is_hashed, probe_static


def _stale(pages):
    return [b for b in findings_from_pages(pages) if b.evidence.get("check") == "static-fallback"]


def test_a_missing_script_answered_with_the_page_is_a_high_finding(context, site_url):
    url = f"{site_url}/spa/"
    probe = probe_static(context, url)
    assert probe.cache_control is None and probe.hashed_bundle.endswith("main.1a2b3c4d.js")
    [answer] = probe.probes
    assert "/spa/static/js/shakedown-missing-" in answer["url"]
    assert answer["status"] == 200 and "text/html" in answer["content_type"]
    [bug] = _stale([PageResult(url=url, status=200, static_probe=probe)])
    assert bug.severity == "high"
    assert bug.title.startswith("Missing script files return the HTML page instead of 404")
    assert "no Cache-Control" in bug.actual and "main.1a2b3c4d.js" in bug.actual


def test_a_site_that_answers_404_and_sends_no_cache_is_quiet(context, site_url):
    url = f"{site_url}/spa-ok/"
    context.new_page().goto(url)  # a second visit is often a 304, which has no Cache-Control
    probe = probe_static(context, url)
    assert probe.cache_control == "no-cache"
    assert [p["status"] for p in probe.probes] == [404]
    assert _stale([PageResult(url=url, status=200, static_probe=probe)]) == []


def test_a_fallback_on_a_page_that_isnt_cached_is_medium():
    probe = StaticProbe(
        page_url="https://shop.test/",
        cache_control="no-cache",
        hashed_bundle="https://shop.test/assets/index-BQx2kd3A.js",
        probes=[{"url": "https://shop.test/assets/shakedown-missing-1.js", "status": 200,
                 "content_type": "text/html"}],
    )  # fmt: skip
    [bug] = _stale([PageResult(url="https://shop.test/", status=200, static_probe=probe)])
    assert bug.severity == "medium"
    assert bug.title == "Missing files under /assets/ return the HTML page instead of 404"


def test_a_crawl_runs_the_probe_on_the_start_page(site_url, tmp_path, browser):
    from worker.config import Settings
    from worker.scan import passive_scan
    from worker.storage import LocalStorage

    settings = Settings(
        _env_file=None, dev_mode=True, data_dir=str(tmp_path), max_pages=1,
        demo_url=site_url, clean_demo_url=site_url,
    )  # fmt: skip
    report = passive_scan(
        f"{site_url}/spa/", settings, LocalStorage(tmp_path), "a7", browser=browser
    )
    assert report.pages[0].static_probe is not None
    assert [b.severity for b in report.bugs if b.evidence.get("check") == "static-fallback"] == [
        "high"
    ]


@pytest.mark.parametrize(
    ("value", "outlives"),
    [
        (None, True),
        ("", True),
        ("no-cache", False),
        ("no-store", False),
        ("public, max-age=60", False),
        ("public, max-age=86400", True),
        ("max-age=0, must-revalidate", False),
        ("public, max-age=31536000, immutable", True),
        ("private", True),
    ],
)
def test_which_html_caching_outlives_a_deploy(value, outlives):
    assert html_may_outlive_a_deploy(value) is outlives


def test_hashed_names_and_folders():
    assert is_hashed("https://a.test/static/js/main.3f9a1c2b.js")
    assert is_hashed("https://a.test/assets/index-BQx2kd3A.js")
    assert not is_hashed("https://a.test/src/main.tsx")
    assert not is_hashed("https://a.test/js/application.js")
    assert folders(["https://a.test/static/js/a.1.js", "https://a.test/static/js/b.js",
                    "https://a.test/static/css/c.css", "https://a.test/@vite/client"]) == [
        ("/static/js/", ".js"), ("/static/css/", ".css")
    ]  # fmt: skip
