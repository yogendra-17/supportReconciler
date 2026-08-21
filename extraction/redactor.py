"""Deterministic PII/PCI redaction — step [a] of the flow.

Runs at the ingestion edge, BEFORE any body text reaches the model, logs, or cache
(BRIEF.md:90, invariant 2 in extraction_hld.md). Pure and hermetic: no model, no
network, no clock. The redactor — not the LLM — is the source of truth for
`pii_detected`, because it is the thing that actually saw and stripped the PII.

Bias: over-redact. A false-positive redaction (a token that looked like a phone
number but wasn't) is cheaper than leaking a real one. Each pattern replaces the
match with a typed placeholder so a human reading the redacted body still knows
what kind of thing was there.

Not a crypto boundary: this defends against PII reaching a model/log, not against a
determined adversary reconstructing it. Contact PII already arrives structured in
`ticket.contact`; this catches PII embedded in the free-text body.
"""

from __future__ import annotations

import re

# Order matters: e-mail before phone, else the digits in an address-like token could
# be half-eaten by the phone pattern. Card before phone for the same reason.
_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
# Indian PAN: 5 letters, 4 digits, 1 letter.
_PAN = re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")
# Payment card: 13–19 digits, optionally in groups of 4 separated by space/hyphen.
_CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")
# Phone: optional +91 / 0 prefix then a 10-digit Indian mobile (leading 6-9), where
# the digits may be split by single spaces/hyphens ("98330 19922", "98330-19922").
# Lookbehind/ahead keep it from biting into a longer pure-digit run.
_PHONE = re.compile(r"(?<!\d)(?:(?:\+?91|0)[ -]?)?[6-9](?:[ -]?\d){9}(?!\d)")

_PATTERNS: tuple[tuple[re.Pattern, str], ...] = (
    (_EMAIL, "[REDACTED_EMAIL]"),
    (_PAN, "[REDACTED_PAN]"),
    (_CARD, "[REDACTED_CARD]"),
    (_PHONE, "[REDACTED_PHONE]"),
)


def redact(body: str) -> tuple[str, bool]:
    """Return (redacted_body, pii_detected).

    `pii_detected` is True iff at least one pattern matched — i.e. iff the redactor
    actually removed something. Empty/None body redacts to "" with pii_detected=False.
    """
    text = body or ""
    hit = False
    for pattern, placeholder in _PATTERNS:
        text, n = pattern.subn(placeholder, text)
        if n:
            hit = True
    return text, hit
