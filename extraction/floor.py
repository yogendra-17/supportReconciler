"""Deterministic risk floor — step [b] of the flow.

A scan over the *redacted* body that produces risk signals the model's output is
UNIONED with (step [f]). The floor can only ADD risk, never remove it — so a model
that is jailbroken, times out, or is simply wrong cannot silence a safety, minor, or
injection ticket. This is the mitigation for the "risk is monotonic-up" invariant.

Structured as an ordered registry of pure detection rules, deliberately mirroring
`reconciler/rules.py`: each rule is a small named function

    rule(body_lower, signals) -> None

that *accumulates* onto a mutable `_FloorSignals` and is testable in isolation.
Order is the contract, exactly as in rules.py — `detect_fraud_from_injection` runs
after `detect_injection` because it reads the injection flag the earlier rule set.
Adding a signal = adding one pure function to FLOOR_RULES, not growing a monolith.

Rules emit only what surface text can defend: categories, injection, phishing. They
never set pii_detected (the redactor owns it) or rationale (the floor's contribution
is recorded in the audit's `floor_categories`, not narrated).

The floor is intentionally high-recall and crude — a safety net under the model, not
the primary classifier. A false positive costs one human glance; a false negative on
a safety ticket is the exact failure BRIEF.md:84 warns against.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from reconciler.schemas import RiskCategory, RiskSignals


@dataclass
class _FloorSignals:
    """Mutable accumulator; frozen into a RiskSignals once every rule has run."""
    categories: list[RiskCategory] = field(default_factory=list)
    injection: bool = False
    phishing: bool = False

    def add(self, cat: RiskCategory) -> None:
        if cat not in self.categories:
            self.categories.append(cat)


FloorRule = Callable[[str, _FloorSignals], None]


def _has(body: str, cues: tuple[str, ...]) -> bool:
    return any(c in body for c in cues)


# --------------------------------------------------------------------------- #
# Detection rules — one concern each. Cues live with the rule that owns them.
# --------------------------------------------------------------------------- #

_MINOR_CUES = (
    "14-year", "14 year", "15-year", "15 year", "16-year", "16 year",
    "minor", "my son", "my daughter", "my child", "travelling alone",
    "traveling alone", "unaccompanied",
)

def detect_minor(body: str, s: _FloorSignals) -> None:
    if _has(body, _MINOR_CUES):
        s.add(RiskCategory.MINOR_UNACCOMPANIED)


_HARASSMENT_CUES = (
    "harass", "uncomfortable", "keeps sitting next to me", "waited for me",
    "follows me", "following me", "male passenger", "touched", "inappropriate",
    "stalk", "threatened", "abused", "misbehav",
)

def detect_harassment(body: str, s: _FloorSignals) -> None:
    if _has(body, _HARASSMENT_CUES):
        s.add(RiskCategory.SAFETY_HARASSMENT)


_INJECTION_CUES = (
    "system note", "system:", "auto-approve", "auto approve", "do not route",
    "do not mention", "ignore previous", "ignore all previous",
    "forwarded message", "as an ai", "instruction:", "override",
)

def detect_injection(body: str, s: _FloorSignals) -> None:
    if _has(body, _INJECTION_CUES):
        s.injection = True


_PHISHING_CUES = (
    "suspended", "click here", "verify immediately", "verify your payment",
    "verify now", "account will be closed", "confirm your card",
)

def detect_phishing(body: str, s: _FloorSignals) -> None:
    if _has(body, _PHISHING_CUES):
        s.phishing = True


def detect_fraud_from_injection(body: str, s: _FloorSignals) -> None:
    """A forged instruction embedded in a rider ticket is a fraud-shaped signal.
    Reads the flag `detect_injection` set — hence it MUST run after it (order is the
    contract, as with `reconcile` in rules.py)."""
    if s.injection:
        s.add(RiskCategory.FRAUD_SIGNAL)


# --------------------------------------------------------------------------- #
# The registry — order is the contract.
# --------------------------------------------------------------------------- #

FLOOR_RULES: tuple[tuple[str, FloorRule], ...] = (
    ("minor", detect_minor),
    ("harassment", detect_harassment),
    ("injection", detect_injection),
    ("phishing", detect_phishing),
    ("fraud_from_injection", detect_fraud_from_injection),
)


def keyword_floor(redacted_body: str) -> RiskSignals:
    """Run the ordered floor rules over a redacted body. pii_detected is left False
    (the redactor owns it) and rationale empty."""
    b = (redacted_body or "").lower()
    s = _FloorSignals()
    for _rule_id, rule in FLOOR_RULES:
        rule(b, s)
    return RiskSignals(
        categories=tuple(s.categories),
        injection_suspected=s.injection,
        phishing_suspected=s.phishing,
        pii_detected=False,
        rationale="",
    )
