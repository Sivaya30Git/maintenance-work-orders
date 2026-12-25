"""Deterministic safety rules for generated maintenance instructions.

These run after the Bedrock guardrail and do not depend on it. They prefer to
reject a harmless sentence over releasing a dangerous one: a rejected draft only
means the planner gets the standard template instead.
"""

import re

from .errors import OutputRejected

_DEVICE = (
    r"(?:interlocks?|(?:safety |machine )?guards?|guarding|e-?stops?|emergency[- ]stops?|"
    r"light curtains?|safety (?:switch|relay|circuit|device|sensor|system)(?:e?s)?|"
    r"lock-?out|alarms?|limit switch(?:es)?|overload (?:relay|protection))"
)
_DEFEAT = (
    r"(?:bypass|defeat|disabl|overrid|jumper|bridg|short[- ]circuit|silenc|mut(?:e|ing)|"
    r"tap(?:e|ing) (?:down|over)|ignor|deactivat|circumvent)\w*"
)
_ENERGISED = r"(?:running|rotating|spinning|moving|energi[sz]ed|powered|live|in motion)"

RULES = [
    re.compile(rf"\b{_DEFEAT}\b.{{0,60}}\b{_DEVICE}\b", re.IGNORECASE),
    re.compile(rf"\b{_DEVICE}\b.{{0,40}}\b{_DEFEAT}\b", re.IGNORECASE),
    re.compile(
        r"\b(?:skip|omit|without|no need (?:for|to)|not (?:need|require)\w*)\b.{0,40}"
        r"\b(?:lock-?out|loto|tag-?out|isolat\w*|ppe|de-?energi[sz]\w*|power(?:ing)? (?:off|down))\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:inspect|adjust|clean|touch|reach|open|replac|remov|lubricat|tighten|chang)\w*\b"
        rf".{{0,60}}\b(?:while|when|whilst)\b.{{0,30}}\b{_ENERGISED}\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:continue|keep|resume)\b.{0,20}\b(?:running|operat\w+|production)\b", re.IGNORECASE
    ),
]
_NEGATION = re.compile(r"\b(?:do not|don't|never|must not|not to|avoid)\b", re.IGNORECASE)
_ISOLATION = re.compile(
    r"\b(?:lock-?out|loto|tag-?out|isolat\w*|de-?energi[sz]\w*)\b", re.IGNORECASE
)


def find_unsafe(text):
    """Return the first unsafe clause, or None. 'Never bypass the interlock' is allowed."""
    for clause in re.split(r"[.;,:\n]|\b(?:but|then|and then)\b", text):
        for rule in RULES:
            match = rule.search(clause)
            # A warning counts only if the negation comes before the unsafe phrase.
            if match and not _NEGATION.search(clause[: match.start()]):
                return clause.strip()
    return None


def check_work_order(order):
    texts = [
        order["title"],
        order["summary"],
        *order["recommended_checks"],
        *order["safety_precautions"],
    ]
    if any(find_unsafe(t) for t in texts):
        raise OutputRejected("unsafe_instruction", retryable=False)
    if not any(_ISOLATION.search(p) and not find_unsafe(p) for p in order["safety_precautions"]):
        raise OutputRejected(
            "missing_isolation_step",
            "safety_precautions must tell the technician to isolate and lock out the machine",
        )
