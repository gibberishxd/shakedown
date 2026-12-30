"""The owner's focus text, read as rules (B3, D151).

A focus like "never log in" or "read-only, live site" was passed to the agent as raw text, and an
agent that read it as "stay away from the login screen" never opened the forms at all (the
real-world comparison: the agent avoided every form). What a team forbids is the final send:
the button that logs in, creates the account, pays, sends or confirms. Opening the screen, reading
it, filling its fields with test data and checking the validation it shows before anything is
sent are still the job.

`parse_focus` finds what the text forbids; `guidance` says how to read it, for the agent's
prompt; `focus_reason` refuses only the final control (a form's submit, or a button named for the
forbidden action), never a link that opens the screen.
"""

import re
from dataclasses import dataclass, field

from worker.safety.actions import ElementInfo

NEGATION = r"(?:never|don'?t|do\s+not|no|without|avoid|must\s+not|mustn'?t|not\s+allowed\s+to)"
READ_ONLY = re.compile(r"read[\s-]?only|live\s+site|real\s+money|production\s+site", re.I)


@dataclass(frozen=True)
class Forbidden:
    label: str  # how the agent is told: "logging in"
    said: str  # how the focus says it
    final: str  # the names of the controls that do it (the final send)


FORBIDDEN = (
    Forbidden(
        "logging in",
        r"log\s*-?\s*in|sign\s*-?\s*in|login|signin",
        r"\b(?:log\s*-?\s*in|sign\s*-?\s*in|login)\b",
    ),
    Forbidden(
        "creating an account",
        r"(?:create|open|make|register)\s+(?:an?\s+|any\s+)?accounts?|sign\s*-?\s*up|signup|register",
        r"create\s+(?:an?\s+)?account|sign\s*-?\s*up|register|join\s+now",
    ),
    Forbidden("submitting forms", r"submit|send\s+(?:any\s+)?forms?", r"\bsubmit\b"),
    Forbidden(
        "sending messages",
        r"\bsend\b|messages?|contact|e-?mails?|chat|support",
        r"\bsend\b|\bpost\b|\bsubmit\b",
    ),
    Forbidden(
        "paying or ordering",
        r"\bpay|buy|purchas|\borders?\b|check\s*-?\s*out",
        r"\bpay\b|place\s+order|buy\s+now|confirm\s+(?:order|payment|purchase)|complete\s+"
        r"(?:order|purchase)",
    ),
    Forbidden(
        "exchanges and transfers",
        r"exchange|transfer|withdraw|deposit|trade",
        r"(?:start|confirm|create|new)\s+(?:an?\s+)?(?:exchange|request|transfer)|exchange\s+now|"
        r"\bwithdraw|\bdeposit|\btransfer\b",
    ),
    Forbidden("uploading files", r"upload", r"upload"),
)
BY_LABEL = {f.label: f for f in FORBIDDEN}


@dataclass
class Focus:
    text: str
    forbidden: list[str] = field(default_factory=list)  # labels, in FORBIDDEN's order
    read_only: bool = False


def parse_focus(text: str | None) -> Focus | None:
    """What the focus forbids: each clause with a negation before a forbidden action ("never log
    in", "don't create an account"); "read-only" or "live site" forbid every final send."""
    if not text or not text.strip():
        return None
    focus = Focus(text=text.strip())
    focus.read_only = bool(READ_ONLY.search(text))
    for clause in re.split(r"[.;\n!?]|,\s*(?:and|but)\s", text):
        for rule in FORBIDDEN:
            pattern = rf"\b{NEGATION}\b(?:\W+\w+){{0,5}}?\W+(?:{rule.said})"
            if re.search(pattern, clause, re.I) and rule.label not in focus.forbidden:
                focus.forbidden.append(rule.label)
    if focus.read_only:
        focus.forbidden = [f.label for f in FORBIDDEN]
    focus.forbidden.sort(key=lambda label: [f.label for f in FORBIDDEN].index(label))
    return focus


def guidance(focus: Focus | None) -> str:
    """The focus and how to read it, for the agent's prompt ("" without a focus)."""
    if focus is None:
        return ""
    lines = [
        "THE OWNER'S FOCUS FOR THIS RUN (their words; it takes precedence over the phases):",
        focus.text,
        "",
        "How to read a prohibition in it: what is forbidden is the FINAL SEND (the button that "
        "logs in, creates the account, pays, sends, confirms or submits), never visiting the "
        "screen. Still open those screens, read them, fill their fields with test data, and check "
        "everything the page shows before anything is sent: validation while typing or on leaving "
        "a field, limits, disabled buttons, error and help texts, what each control offers.",
    ]
    if focus.forbidden:
        lines.append(f"Never press the final button for: {', '.join(focus.forbidden)}.")
    if focus.read_only:
        lines.append(
            "This is a live site, read-only: nothing is sent to it even if a button is pressed. "
            "Don't press final buttons anyway, and don't report a form that seems to do nothing "
            "because its request was refused."
        )
    return "\n".join(lines)


def focus_reason(info: ElementInfo, focus: Focus | None) -> str | None:
    """Why the owner's focus refuses activating this control, or None. A link (opening a
    screen) is never refused; a form's submit is when forms are forbidden; a button is when its
    name says it does a forbidden action."""
    if focus is None or not focus.forbidden or info.is_plain_link:
        return None
    if info.role not in ("button", "menuitem") and info.input_type not in ("submit", "button"):
        return None
    name = " ".join(filter(None, [info.name, info.aria_label, info.value]))
    submits_form = bool(info.form_action) and info.input_type in (None, "", "submit")
    for label in focus.forbidden:
        rule = BY_LABEL[label]
        if (label == "submitting forms" and submits_form) or re.search(rule.final, name, re.I):
            return (
                f"the owner's focus forbids {label}: this is the final send. You can still open "
                "the screen, fill its fields and check what it shows before sending"
            )
    return None
