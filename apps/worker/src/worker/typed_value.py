"""Did a field accept what was typed into it? (A8, D149)

A field can look ready and ignore typing: an amount that stays empty until two other choices are
made, a read-only field styled like an editable one. Playwright's `fill` either succeeds quietly
(the page resets the value) or times out ("element is not editable"), and the agent read neither
as a finding (real-world blind spot IT-2, ground truth G8). After typing, the agents now read the
value back and are told when it didn't change. What that means is the agent's call.
"""

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Locator

# The value a visitor sees in the field (a text field, a textarea, a contenteditable).
READ_VALUE_JS = (
    "(el) => el.isContentEditable ? el.innerText : ('value' in el ? String(el.value) : null)"
)
NOT_EDITABLE = ("not editable", "not enabled", "readonly", "read-only", "disabled")


def field_value(locator: Locator) -> str | None:
    try:
        return locator.first.evaluate(READ_VALUE_JS)
    except PlaywrightError:
        return None


def refused(before: str | None, after: str | None, text: str) -> str | None:
    """The note for the agent when typing `text` left the value as it was; None when the value
    changed (even if the page formatted it) or can't be read."""
    if not text or after is None or after != before or after == text:
        return None
    return f"this input did not accept typing (value still {after!r})"


def refused_by_error(error: Exception, value: str | None) -> str | None:
    """The note when typing failed because the field can't be edited (read-only, disabled)."""
    message = str(error).lower()
    if not any(word in message for word in NOT_EDITABLE):
        return None
    shown = "" if value is None else f" (value still {value!r})"
    return f"this input did not accept typing: it is read-only or disabled{shown}"
