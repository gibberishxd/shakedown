"""A6 (D148): localisation. A page visited in English and another language: untranslated text,
an English title or description, text cut off only in the translation, English toasts."""

import pytest

from worker.findings import findings_from_pages
from worker.localisation import english_like, language, pair_key


def _visit(context, url):
    from worker.browser import VisitOptions, visit_page

    options = VisitOptions(run_axe=False, check_layout=False, check_meta=False,
                           probe_scroll_shift=False)  # fmt: skip
    return visit_page(context, url, options)[0]


def _l10n(bugs):
    return {b.evidence["check"]: b for b in bugs if b.evidence.get("check", "").startswith("l10n")}


def test_a_translation_with_english_left_in_it(context, site_url):
    en = _visit(context, f"{site_url}/i18n.html?lang=en")
    ka = _visit(context, f"{site_url}/i18n.html?lang=ka")
    assert (en.page_text.lang, ka.page_text.lang) == ("en", "ka")
    found = _l10n(findings_from_pages([en, ka]))
    assert set(found) == {"l10n-text", "l10n-title", "l10n-description", "l10n-truncated",
                          "l10n-toast"}  # fmt: skip
    assert found["l10n-text"].evidence["items"] == ["Email"]  # not the site's name, not USD
    assert found["l10n-text"].title == "Untranslated text on the KA page: 'Email'"
    assert found["l10n-truncated"].severity == "medium"
    assert "აირჩიეთ" in found["l10n-truncated"].title
    assert found["l10n-toast"].evidence["items"] == ["Not found"]


def test_a_full_translation_is_quiet(context, site_url):
    en = _visit(context, f"{site_url}/i18n.html?lang=en&fixed")
    ka = _visit(context, f"{site_url}/i18n.html?lang=ka&fixed")
    assert _l10n(findings_from_pages([en, ka])) == {}


def test_a_page_seen_in_one_language_only_is_not_compared(context, site_url):
    ka = _visit(context, f"{site_url}/i18n.html?lang=ka")
    assert set(_l10n(findings_from_pages([ka]))) == {"l10n-toast"}  # a toast needs no pair


@pytest.mark.parametrize(
    ("url", "key"),
    [
        ("https://a.test/platform/orders?lang=KA", "https://a.test/platform/orders"),
        ("https://a.test/ka/platform/orders", "https://a.test/platform/orders"),
        ("https://a.test/en-US/offices?q=1", "https://a.test/offices?q=1"),
    ],
)
def test_translations_pair_by_url(url, key):
    assert pair_key(url) == key


def test_the_language_comes_from_the_page_or_the_url():
    assert language("https://a.test/x?lang=KA", None) == "ka"
    assert language("https://a.test/ru/x", None) == "ru"
    assert language("https://a.test/x", None) is None


@pytest.mark.parametrize(
    ("text", "english"),
    [
        ("Email", True),
        ("Select asset", True),
        ("Could not load exchanges", True),
        ("USD", False),
        ("1,250.00", False),
        ("Demo Exchange", True),  # a name with a common word: the site's name is skipped apart
        ("Tbilisi", False),
        ("ელ-ფოსტა", False),
        ("Не найдено", False),
    ],
)
def test_english_like(text, english):
    assert english_like(text) is english
