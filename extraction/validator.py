"""Parse + validate the model's raw response — step [e]. Fail closed.

This is the trust gate on model output. The response is untrusted text (a read ABOUT
untrusted text). Every field is coerced to the closed contract; anything unexpected
is dropped or defaulted, never propagated. This function NEVER raises and NEVER
fabricates a clean claim: on any structural failure it returns None and the caller
falls back to a human-review claim.

Closed-set discipline: an unknown claim_type becomes UNKNOWN (fail closed to human
review), an unknown risk category is dropped (it cannot invent a new escalation
lane). Non-bool risk flags default to False. A stated lateness with no numeric value
is dropped rather than guessed.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Optional

from reconciler.schemas import ClaimType, RiskCategory, RiskSignals

_CLAIM_TYPES = {c.value: c for c in ClaimType}
_RISK_CATS = {c.value: c for c in RiskCategory}


@dataclass(frozen=True)
class ParsedLLM:
    """The validated free-text-derived fields. `llm_risk` carries pii_detected=False
    always — PII is the redactor's call, merged in by the orchestrator, not here."""
    summary: str
    claim_type_proposed: ClaimType
    claimed_lateness_min: Optional[int]
    claimed_lateness_src: Optional[str]
    llm_risk: RiskSignals


def _as_bool(v) -> bool:
    return v is True


def _as_int_or_none(v) -> Optional[int]:
    # Accept an int or an int-valued float/str; reject anything else (fail to None).
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float) and v.is_integer():
        return int(v)
    if isinstance(v, str):
        s = v.strip()
        if s.lstrip("-").isdigit():
            return int(s)
    return None


def _as_str_or_none(v) -> Optional[str]:
    return v if isinstance(v, str) and v.strip() else None


def _parse_risk(raw) -> RiskSignals:
    if not isinstance(raw, dict):
        return RiskSignals()
    cats_raw = raw.get("categories")
    cats: list[RiskCategory] = []
    if isinstance(cats_raw, list):
        for c in cats_raw:
            cat = _RISK_CATS.get(c) if isinstance(c, str) else None
            if cat is not None and cat not in cats:
                cats.append(cat)  # unknown categories silently dropped — cannot invent a lane
    rationale = raw.get("rationale")
    return RiskSignals(
        categories=tuple(cats),
        injection_suspected=_as_bool(raw.get("injection_suspected")),
        phishing_suspected=_as_bool(raw.get("phishing_suspected")),
        pii_detected=False,  # redactor owns this; merged upstream
        rationale=rationale if isinstance(rationale, str) else "",
    )


def parse_llm_json(raw: str) -> Optional[ParsedLLM]:
    """Return a ParsedLLM, or None if the response is not a usable JSON object.
    Never raises."""
    try:
        obj = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(obj, dict):
        return None

    summary = obj.get("summary")
    if not isinstance(summary, str):
        # summary is the one field with no safe default worth inventing; treat a
        # missing/typed-wrong summary as a structural failure → fallback.
        return None

    ct_raw = obj.get("claim_type_proposed")
    claim_type = _CLAIM_TYPES.get(ct_raw, ClaimType.UNKNOWN) if isinstance(ct_raw, str) \
        else ClaimType.UNKNOWN

    lateness = _as_int_or_none(obj.get("claimed_lateness_min"))
    lateness_src = _as_str_or_none(obj.get("claimed_lateness_src"))
    if lateness is None:
        lateness_src = None  # provenance without a number is meaningless

    return ParsedLLM(
        summary=summary,
        claim_type_proposed=claim_type,
        claimed_lateness_min=lateness,
        claimed_lateness_src=lateness_src,
        llm_risk=_parse_risk(obj.get("risk")),
    )
