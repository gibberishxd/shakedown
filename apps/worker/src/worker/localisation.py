"""Localisation checks (A6, D148), for pages the crawl visited in more than one language.

A page and its translation are paired by their URL with the language taken out (a `lang`,
`locale` or `hl` parameter, or a leading /ka/ or /ka-GE/ segment). Against the English version:
(a) visible text that is identical on both and made of common English words: untranslated;
(b) the same English page title or description;
(c) text cut off (an ellipsis, or clipped overflow) on the translation where the English one fits;
(d) toasts and alerts in English on a non-English page.

What a visit reads (`PAGE_TEXT_JS`) is small: short visible texts, the title and description,
cut-off elements and toast or alert text. The check itself needs no model.
"""

import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page

from worker.report import PageText

MAX_TEXTS = 250
LANG_PARAMS = {"lang", "locale", "hl", "language", "lng"}
LANG_SEGMENT = re.compile(r"^[a-z]{2}(?:-[A-Za-z]{2})?$")

PAGE_TEXT_JS = """(max) => {
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
  };
  const cssPath = /*CSS_PATH*/;
  const texts = [];
  const seen = new Set();
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n = walker.nextNode(); n && texts.length < max; n = walker.nextNode()) {
    const text = n.textContent.replace(/\\s+/g, ' ').trim();
    const parent = n.parentElement;
    if (text.length < 2 || text.length > 120 || seen.has(text) || !parent) continue;
    if (['SCRIPT', 'STYLE', 'NOSCRIPT'].includes(parent.tagName) || !visible(parent)) continue;
    seen.add(text);
    texts.push(text);
  }
  for (const el of document.querySelectorAll('input[placeholder], [aria-label]')) {
    const text = (el.getAttribute('placeholder') || el.getAttribute('aria-label') || '').trim();
    if (text.length >= 2 && !seen.has(text) && visible(el) && texts.length < max) {
      seen.add(text);
      texts.push(text);
    }
  }
  const truncated = [];
  const kinds = 'button, a, label, span, td, th, li, p, h1, h2, h3, h4, div';
  const all = document.body.querySelectorAll(kinds);
  for (let i = 0; i < all.length && i < 4000 && truncated.length < 20; i++) {
    const el = all[i];
    const own = [...el.childNodes].some((c) => c.nodeType === 3 && c.textContent.trim());
    if (!own || !visible(el)) continue;
    const s = getComputedStyle(el);
    const clips = s.textOverflow === 'ellipsis' || (/(hidden|clip)/.test(s.overflowX)
      && s.whiteSpace.startsWith('nowrap'));
    if (clips && el.scrollWidth > el.clientWidth + 1) {
      truncated.push({ selector: cssPath(el), text: el.textContent.trim().slice(0, 80),
                       tag: el.tagName.toLowerCase() });
    }
  }
  const toasts = [];
  const toastSel = '[role=alert], [role=status], [aria-live], [class*=toast i], '
    + '[class*=snackbar i], [class*=notification i]';
  for (const el of document.querySelectorAll(toastSel)) {
    const text = (el.innerText || '').replace(/\\s+/g, ' ').trim();
    if (text && visible(el) && !toasts.includes(text) && toasts.length < 10) {
      toasts.push(text.slice(0, 160));
    }
  }
  const meta = document.querySelector('meta[name="description"]');
  return { lang: document.documentElement.lang || null, title: document.title || null,
           description: meta ? meta.content : null, texts, truncated, toasts };
}"""

# Common English words of web interfaces. A text counts as English when at least half its words
# are here (names, codes and units aren't). The list is in D148; extend it there.
COMMON_WORDS = frozenset(
    """
    a about account active add address all amount an and any are as at back balance bank be
    before book booking bookings buy by can cancel card cart cash change check checkout choose
    city clear close code confirm contact continue copy could country create currency current
    date day days delete deposit description details do done download edit email empty enter
    error exchange exchanges failed fee fees filter find first for forgot found free from full
    get go has have help here hidden history home how if in information is it item items language
    last later learn less limit list load loading log login logout manage max maximum menu
    message min minimum more my name new next no none not notification notifications now number
    of off office offices on only open or order orders other our out page password pay payment
    phone please policy price prices privacy profile quantity rate rates read receive recent
    remove request required reset results return returns review save search see select send
    service settings shipping show sign size sold some sorry start status submit success summary
    support terms the there this time to today total try type up update upload user username
    verify view wallet was we welcome what when where which will with withdraw you your could
    asset assets amount currency rate selected selecting unexpected went wrong something
    """.split()
)
WORD = re.compile(r"[A-Za-z]+")


def non_latin_letter(text: str) -> bool:
    """A letter outside the Latin scripts (Georgian, Cyrillic...); punctuation doesn't count."""
    return any(ch.isalpha() and ch > "\u024f" for ch in text)


def read_page_text(page: Page) -> PageText | None:
    from worker.agent.observe import CSS_PATH_JS

    try:
        data = page.evaluate(PAGE_TEXT_JS.replace("/*CSS_PATH*/", CSS_PATH_JS), MAX_TEXTS)
    except PlaywrightError:
        return None
    return PageText(**data)


def language(url: str, text: PageText | None) -> str | None:
    """The page's language: its <html lang>, else its URL's language parameter or segment."""
    if text is not None and text.lang:
        return text.lang.split("-")[0].lower()
    parts = urlsplit(url)
    for name, value in parse_qsl(parts.query):
        if name.lower() in LANG_PARAMS and value:
            return value.split("-")[0].lower()
    first = parts.path.strip("/").split("/")[0]
    return first.split("-")[0].lower() if LANG_SEGMENT.match(first) else None


def pair_key(url: str) -> str:
    """The URL with its language taken out: a page and its translations share it."""
    parts = urlsplit(url)
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if k.lower() not in LANG_PARAMS])
    segments = parts.path.strip("/").split("/")
    if segments and LANG_SEGMENT.match(segments[0]):
        segments = segments[1:]
    path = "/" + "/".join(s for s in segments if s)
    return urlunsplit((parts.scheme, parts.netloc, path, query, ""))


def english_like(text: str) -> bool:
    """Made of common English words: Latin letters only, and at least half the words common
    English (so names, codes like USD and numbers don't count)."""
    if non_latin_letter(text):
        return False
    words = [w.lower() for w in WORD.findall(text)]
    if not words or all(len(w) < 2 for w in words):
        return False
    common = sum(1 for w in words if w in COMMON_WORDS)
    return common >= 1 and common * 2 >= len(words)
