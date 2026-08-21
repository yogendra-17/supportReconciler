"""Route policy — the one place that maps a finished ReconciliationResult to queues.

Kept deliberately separate from the reconciliation rules: rules produce facts, this
layer decides where those facts go. One function, one precedence ladder, one priority
policy — so routing is auditable and changeable in isolation, and a rule can never
quietly bake in a destination.

Routing consumes ONLY the ReconciliationResult (verdict, flags, trust flags, risk,
derived type). It never reads ticket body text — body cannot set routing (constraint).
It emits no amount to pay.
"""

from __future__ import annotations

from dataclasses import dataclass

from .schemas import (
    ClaimType,
    ClaimVerdict,
    EvidenceFlag,
    Priority,
    ReconciliationResult,
    RiskCategory,
    RouteQueue,
    TrustFlag,
)

# Claim types whose resolution can move money → the refund path.
_MONEY_TYPES = frozenset({
    ClaimType.NO_SHOW,
    ClaimType.LATENESS,
    ClaimType.AMOUNT_DISPUTE,
    ClaimType.DUPLICATE_CHARGE,
})
# Non-money operational complaints → ops investigation.
_OPS_TYPES = frozenset({
    ClaimType.ROUTE_DEVIATION,
    ClaimType.SERVICE_QUALITY,
})
_SAFETY_CATS = frozenset({
    RiskCategory.SAFETY_HARASSMENT,
    RiskCategory.MINOR_UNACCOMPANIED,
})


@dataclass(frozen=True)
class RouteDecision:
    primary_route: RouteQueue
    also_notify: tuple[RouteQueue, ...]
    priority: Priority
    priority_source: str   # "policy" | "risk"


def route_policy(result: ReconciliationResult) -> RouteDecision:
    flags = set(result.evidence_flags)
    trust = set(result.trust_flags)
    risk = set(result.risk_categories)
    ct = result.claim_type_derived

    primary = _primary_route(ct, flags)
    # Fail-safe: a ticket carrying ANY risk category or a trust-boundary flag
    # (injection / phishing) must never be auto-replied, however it was classified.
    # A mislabelled INFO ticket that is actually an injection attempt goes to a human.
    if primary == RouteQueue.AUTO_REPLY and (risk or trust):
        primary = RouteQueue.HUMAN_REVIEW
    also = _also_notify(primary, ct, result.verdict, flags)
    priority, source = _priority(primary, risk, trust)
    return RouteDecision(primary, tuple(also), priority, source)


def _primary_route(ct: ClaimType, flags: set) -> RouteQueue:
    """First match wins. Safety is absolute and sits at the top."""
    # 1. Safety — overrides everything, however phrased (BRIEF.md:84).
    if ct == ClaimType.SAFETY:
        return RouteQueue.SAFETY_ESCALATION
    # 2. Double-charge shape → payments/billing, not a per-trip refund.
    if ct == ClaimType.DUPLICATE_CHARGE:
        return RouteQueue.DUPLICATE_CHARGE_INVESTIGATION
    # 3. Trip money claim → refund review (verdict rides along; human sets amount).
    if ct in _MONEY_TYPES:
        return RouteQueue.REFUND_REVIEW
    # 4. Non-money service defect → ops.
    if ct in _OPS_TYPES:
        return RouteQueue.OPS_INVESTIGATION
    # 5. Informational → system drafts a reply, no human.
    if ct == ClaimType.INFO:
        return RouteQueue.AUTO_REPLY
    # 6. Unknown / unclassifiable → explicit human review (fail closed).
    return RouteQueue.HUMAN_REVIEW


def _also_notify(primary: RouteQueue, ct: ClaimType, verdict: ClaimVerdict,
                 flags: set) -> list:
    """Secondary workflows to notify. A ticket can legitimately need more than one."""
    also: list = []
    # Genuine no-show is both a refund case and an operational service failure.
    if ct == ClaimType.NO_SHOW and verdict == ClaimVerdict.SUPPORTED:
        also.append(RouteQueue.OPS_INVESTIGATION)
    # Ledger defects on the trip → finance-ops cleanup, independent of the rider outcome.
    if flags & {EvidenceFlag.OVER_REFUND, EvidenceFlag.LEDGER_CONTRADICTION}:
        also.append(RouteQueue.FINANCE_OPS_BACKLOG)
    # A duplicate booking row seen on a non-duplicate-charge path still deserves a
    # payments look — surfaced, not concluded.
    if (EvidenceFlag.DUP_BOOKING in flags
            and primary != RouteQueue.DUPLICATE_CHARGE_INVESTIGATION):
        also.append(RouteQueue.DUPLICATE_CHARGE_INVESTIGATION)
    # De-dup while preserving order; never include the primary in also_notify.
    seen = {primary}
    ordered = []
    for q in also:
        if q not in seen:
            seen.add(q)
            ordered.append(q)
    return ordered


def _priority(primary: RouteQueue, risk: set, trust: set) -> tuple[Priority, str]:
    """Priority policy. Risk can only RAISE priority (never lower it), and only risk /
    fixed policy set it — never body text."""
    # P1: safety, fraud signal, or an injection attempt (fraud-shaped). Human now.
    if (risk & _SAFETY_CATS) or RiskCategory.FRAUD_SIGNAL in risk \
            or TrustFlag.INJECTION_DETECTED in trust:
        return Priority.P1, "risk"
    # P2: consequential / money paths a human must decide.
    if primary in (RouteQueue.REFUND_REVIEW,
                   RouteQueue.DUPLICATE_CHARGE_INVESTIGATION,
                   RouteQueue.HUMAN_REVIEW):
        return Priority.P2, "policy"
    # P3: async / informational (ops, finance backlog, auto-reply).
    return Priority.P3, "policy"
