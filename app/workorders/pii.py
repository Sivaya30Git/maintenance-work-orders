"""First masking layer: deterministic, runs in our own code before any Bedrock call.

The operator's name arrives in its own field, so it can be masked exactly in the
free text. Names of other people cannot be found with patterns; the Bedrock
guardrail is the second layer for those.
"""

import re
from collections import Counter

PATTERNS = [
    ("EMAIL", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    ("EMPLOYEE_ID", re.compile(r"\bEMP[-\s]?\d{3,6}\b", re.IGNORECASE)),
    # Sri Lankan NIC: nine digits plus V/X, or twelve digits.
    ("NATIONAL_ID", re.compile(r"\b(?:\d{9}[VXvx]|\d{12})\b")),
    # +94 77 123 4567, 0094771234567, 077-1234567 and similar.
    ("PHONE", re.compile(r"(?<!\w)(?:\+94|0094|0)[\s-]?\d{2}[\s-]?\d{3}[\s-]?\d{4}\b")),
    # Other international numbers written with a leading plus.
    ("PHONE", re.compile(r"\+\d{1,3}(?:[\s-]?\d){7,12}\b")),
]


def mask(text, known_names=()):
    """Return (masked text, Counter of what was masked). Never returns the originals."""
    counts = Counter()

    def substitute(label, pattern, value):
        value, found = pattern.subn(f"[{label}]", value)
        if found:
            counts[label] += found
        return value

    for label, pattern in PATTERNS:
        text = substitute(label, pattern, text)
    for name in known_names:
        # The full name first, then each part ("Nimal Perera" -> "Nimal", "Perera").
        parts = [name.strip(), *sorted(re.findall(r"[^\W\d_]{3,}", name), key=len, reverse=True)]
        for part in filter(None, parts):
            pattern = re.compile(rf"(?<!\w){re.escape(part)}(?!\w)", re.IGNORECASE)
            text = substitute("NAME", pattern, text)
    return text, counts


def contains_pii(text, known_names=()):
    return bool(mask(text, known_names)[1])
