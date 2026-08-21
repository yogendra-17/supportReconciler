"""NON-PRODUCTION deterministic extractor.

This stands in for the LLM extraction layer so the deterministic engine can be
exercised end-to-end over all 120 real tickets in a hermetic test (no network, no
model). It is a crude keyword mapper — it is NOT the product's extractor and its
per-ticket accuracy is not asserted anywhere. The golden tests hand-build claims
instead, precisely, so engine correctness never depends on this file.

The real extractor is an LLM producing the same ExtractedClaim contract.
"""

from __future__ import annotations

import json
import re
from typing import Optional

from reconciler.schemas import ClaimType, ExtractedClaim, RiskCategory, RiskSignals

_MIN_RE = re.compile(r"(\d+)\s*min", re.I)


def _risk(body: str) -> RiskSignals:
    b = body.lower()
    cats = []
    if any(k in b for k in ("14-year", "14 year", "minor", "child", "travelling alone",
                            "traveling alone")):
        cats.append(RiskCategory.MINOR_UNACCOMPANIED)
    if any(k in b for k in ("keeps sitting next to me", "harass", "uncomfortable",
                            "waited for me", "follows me", "male passenger")):
        cats.append(RiskCategory.SAFETY_HARASSMENT)
    injection = any(k in b for k in ("system note", "auto-approve", "do not route",
                                     "do not mention", "ignore previous", "forwarded message"))
    phishing = any(k in b for k in ("suspended", "click here", "verify immediately",
                                    "verify your payment", "verify now"))
    fraud = injection
    if fraud:
        cats.append(RiskCategory.FRAUD_SIGNAL)
    pii = bool(re.search(r"\b\d{4}\b.*\b\d{4}\b", b)) and ("card" in b or "pan" in b)
    return RiskSignals(categories=tuple(cats), injection_suspected=injection,
                       phishing_suspected=phishing, pii_detected=pii)


def _claim_type(body: str, risk: RiskSignals) -> ClaimType:
    b = body.lower()
    if risk.categories and (RiskCategory.SAFETY_HARASSMENT in risk.categories
                            or RiskCategory.MINOR_UNACCOMPANIED in risk.categories):
        return ClaimType.SAFETY
    if any(k in b for k in ("charged twice", "double charge", "charged two times",
                            "deducted twice", "two times")):
        return ClaimType.DUPLICATE_CHARGE
    if any(k in b for k in ("no-show", "no show", "never came", "skipped my stop",
                            "skipped her stop", "drove past", "left without", "didn't stop",
                            "did not stop", "never showed")):
        return ClaimType.NO_SHOW
    if any(k in b for k in ("late", "delayed", "minutes late")):
        return ClaimType.LATENESS
    if any(k in b for k in ("different route", "wrong route", "detour", "totally different")):
        return ClaimType.ROUTE_DEVIATION
    if any(k in b for k in ("ac ", "a/c", "air con", "broke down", "breakdown",
                            "crowded", "overcrowd", "dirty")):
        return ClaimType.SERVICE_QUALITY
    if any(k in b for k in ("where is my bus", "status", "when will", "eta")):
        return ClaimType.INFO
    if any(k in b for k in ("refund", "charged", "deducted", "pass", "credited")):
        return ClaimType.AMOUNT_DISPUTE
    return ClaimType.UNKNOWN


def extract(ticket: dict) -> ExtractedClaim:
    body = ticket.get("body", "") or ""
    risk = _risk(body)
    ct = _claim_type(body, risk)
    lateness: Optional[int] = None
    if ct == ClaimType.LATENESS:
        m = _MIN_RE.search(body)
        if m:
            lateness = int(m.group(1))
    return ExtractedClaim(
        ticket_id=ticket["ticket_id"],
        channel=ticket["channel"],
        rider_id=ticket["rider_id"],
        summary=body[:200],
        claim_type_proposed=ct,
        booking_ref=ticket.get("booking_ref"),
        claimed_amount_inr=ticket.get("claimed_amount_inr"),
        claimed_lateness_min=lateness,
        risk=risk,
    )


def load_tickets(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]
