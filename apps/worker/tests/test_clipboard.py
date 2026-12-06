"""Open question 8: our test browser must allow what a real user's browser allows.

A real browser lets a page write to the clipboard after a click (and read it after the user
agrees). Headless Chromium has no clipboard permission by default, so a site's "Copy" button
throws NotAllowedError in our browser only, and that error came back as the site's bug
(IT-Tools, run 9). Every context the worker opens (crawl, loop, deep mode, replay, flows)
comes from guarded_browser, which grants both permissions."""

from worker.config import Settings
from worker.scan import guarded_browser


def open_clipboard_page(site_url, browser):
    settings = Settings(_env_file=None, dev_mode=True, demo_url=f"{site_url}/")
    return guarded_browser(settings, f"{site_url}/", browser)


def test_a_copy_button_works_in_the_workers_browser(site_url, browser):
    with open_clipboard_page(site_url, browser) as (new_context, _):
        context = new_context()
        try:
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"{site_url}/clipboard.html")
            page.click("#copy")
            page.wait_for_function("document.getElementById('done').textContent === 'Copied'")
            page.click("#paste")
            page.wait_for_function("document.getElementById('pasted').textContent !== ''")
            assert page.text_content("#pasted") == "ABC-123"
            assert errors == []
        finally:
            context.close()


def test_without_the_permission_headless_chromium_refuses(context, site_url):
    """Why the grant is needed: a plain context throws the error a real user never sees."""
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(f"{site_url}/clipboard.html")
    page.click("#copy")
    page.wait_for_timeout(300)
    assert any("writeText" in e and "permission denied" in e for e in errors), errors
