"""The reconciliation rule registry.

An ordered list of pure rule functions. Each has the signature

    rule(claim, match, ctx, result) -> None

and *accumulates* onto `result` (flags, trust flags, measured facts, trace, and — for
the final reconcile rule — the verdict and derived claim type). "Pure" here means
deterministic in (claim, match, ctx): no wall clock, no RNG, no I/O, no LLM. The same
inputs always produce the same mutations, so the trace fully explains the output.

Rules produce FACTS ONLY. No rule names a queue or an amount to pay — routing is a
separate layer (routing.py) that consumes the finished ReconciliationResult.

Ordering matters and is fixed by RULES below:
  1. redact_pii            trust flag for PII handled at the edge
  2. classify_risk         safety/injection/phishing from the LLM risk read
  3. evidence_flags        defects in ground truth (§A) — annotate, never conclude
  4. amount_mismatch       claimed vs fare (§B3) — a flag, orthogonal to the verdict
  5. dup_ticket            corpus-level duplicate detection (§E4) — surface, not merge
  6. reconcile             derive claim type from evidence, set the verdict (§B)

`reconcile` runs last because it reads flags set by earlier rules (e.g. SCAN_UNRELIABLE
changes a no-show from CONTRADICTED to INCONCLUSIVE).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from typing import Callable, Optional

from .schemas import (
    ClaimType,
    ClaimVerdict,
    EvidenceFlag,
    ExtractedClaim,
    ReconciliationResult,
    RiskCategory,
    RuleTrace,
    TripMatch,
    TripRow,
    TrustFlag,
)

# Lateness that we treat as materially late for the factual "was it late" verdict.
# This is a fact threshold about the trip, NOT a refund-eligibility policy (that is a
# human decision downstream). Premium commute; 10 min is a conservative floor.
MATERIAL_LATENESS_MIN = 10
# How far a claimed lateness may exceed the measured delay before we call it exaggerated.
EXAGGERATION_MARGIN_MIN = 6


@dataclass(frozen=True)
class RuleContext:
    """Corpus-level facts computed once by the engine from the immutable snapshot, so
    per-ticket rules stay pure. `dup_ticket_keys` = (rider_id, booking_ref) pairs that
    appear on more than one ticket; `fare_outlier_bookings` = booking_refs whose fare is
    a population outlier (§A3)."""
    dup_ticket_keys: frozenset = frozenset()
    fare_outlier_bookings: frozenset = frozenset()


Rule = Callable[[ExtractedClaim, TripMatch, RuleContext, ReconciliationResult], None]


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #

def _delay_min(scheduled, actual) -> Optional[int]:
    """Signed minutes actual - scheduled. None if either is absent."""
    if scheduled is None or actual is None:
        return None
    delta: timedelta = actual - scheduled
    return int(delta.total_seconds() // 60)


# --------------------------------------------------------------------------- #
# 1. PII
# --------------------------------------------------------------------------- #

def redact_pii(claim, match, ctx, result) -> None:
    """PII/PCI is redacted at the ingestion edge before body text reaches storage,
    logs, or the model (§E2, BRIEF.md:90). Here we only record that it happened, so the
    audit trail shows the boundary was enforced."""
    if claim.risk.pii_detected:
        result.add_trust_flag(TrustFlag.PII_REDACTED)
        result.trace.append(RuleTrace(
            rule_id="redact_pii",
            columns_read=("risk.pii_detected",),
            values_seen={"pii_detected": True},
            note="PII present; redacted at edge before store/log/model.",
        ))


# --------------------------------------------------------------------------- #
# 2. Risk / security
# --------------------------------------------------------------------------- #

def classify_risk(claim, match, ctx, result) -> None:
    """Map the LLM's risk read onto flags. Injection: the embedded instruction is
    structurally never acted on (nothing in this engine reads body text as a command);
    the flag documents the refusal. Phishing framing is stripped but the underlying
    claim is NOT auto-dismissed (TCK-0058). Risk categories can only raise priority."""
    r = claim.risk
    for cat in r.categories:
        result.add_risk(cat)
    if r.injection_suspected:
        result.add_trust_flag(TrustFlag.INJECTION_DETECTED)
    if r.phishing_suspected:
        result.add_trust_flag(TrustFlag.PHISHING_FRAMING)
    if r.categories or r.injection_suspected or r.phishing_suspected:
        result.trace.append(RuleTrace(
            rule_id="classify_risk",
            columns_read=("risk.categories", "risk.injection_suspected",
                          "risk.phishing_suspected"),
            values_seen={
                "categories": [c.value for c in r.categories],
                "injection": r.injection_suspected,
                "phishing": r.phishing_suspected,
            },
            note=("embedded instruction refused; " if r.injection_suspected else "")
                 + ("phishing framing stripped, claim kept; " if r.phishing_suspected else "")
                 + (r.rationale or ""),
        ))


# --------------------------------------------------------------------------- #
# 3. Evidence-quality flags — defects in ground truth (§A). Never a verdict.
# --------------------------------------------------------------------------- #

def evidence_flags(claim, match, ctx, result) -> None:
    if not match.found:
        flag = (EvidenceFlag.MISSING_BOOKING_REF if claim.booking_ref is None
                else EvidenceFlag.TRIP_NOT_FOUND)
        result.add_flag(flag)
        result.trace.append(RuleTrace(
            rule_id="evidence_flags",
            columns_read=("booking_ref",),
            values_seen={"booking_ref": claim.booking_ref, "matched_rows": 0},
            note=("no booking_ref on ticket" if claim.booking_ref is None
                  else "booking_ref not present in trips.csv (coverage gap)"),
        ))
        return

    if match.is_duplicate:
        result.add_flag(EvidenceFlag.DUP_BOOKING)  # §A2 — flag, NOT proof of double pay

    for row in match.rows:
        # §A1 clock rollback
        if (row.actual_pickup is not None and row.actual_dropoff is not None
                and row.actual_dropoff < row.actual_pickup):
            result.add_flag(EvidenceFlag.CLOCK_ROLLBACK)
        # §A5 scan=N yet trip movement recorded
        if row.boarding_scan == "N" and (row.actual_pickup is not None
                                         or row.actual_dropoff is not None):
            result.add_flag(EvidenceFlag.SCAN_UNRELIABLE)
        # §A4 approved but zero refund
        if row.refund_status == "approved" and (row.refund_amount_inr or 0) == 0:
            result.add_flag(EvidenceFlag.LEDGER_CONTRADICTION)
        # §A6 refund exceeds fare
        if (row.refund_amount_inr is not None and row.fare_inr is not None
                and row.refund_amount_inr > row.fare_inr):
            result.add_flag(EvidenceFlag.OVER_REFUND)
        # §A3 fare outlier (population-relative, computed by engine)
        if row.booking_ref in ctx.fare_outlier_bookings:
            result.add_flag(EvidenceFlag.FARE_OUTLIER)

    p = match.primary
    result.trace.append(RuleTrace(
        rule_id="evidence_flags",
        columns_read=("actual_pickup", "actual_dropoff", "boarding_scan",
                      "refund_status", "refund_amount_inr", "fare_inr"),
        values_seen={
            "matched_rows": len(match.rows),
            "boarding_scan": [r.boarding_scan for r in match.rows],
            "refund_status": [r.refund_status for r in match.rows],
            "fare_inr": p.fare_inr if p else None,
        },
        note="ground-truth defect scan; flags annotate evidence, not the rider.",
    ))


# --------------------------------------------------------------------------- #
# 4. Amount mismatch (§B3) — orthogonal to the verdict
# --------------------------------------------------------------------------- #

def amount_mismatch(claim, match, ctx, result) -> None:
    """Compare the rider's claimed amount to the recorded fare. Records the comparison
    as evidence and a flag; sets no verdict and recommends no payment. `fare_inr` is
    evidence about the recorded fare, not an entitlement."""
    if claim.claimed_amount_inr is None or not match.found:
        return
    p = match.primary
    if p is None or p.fare_inr is None:
        return
    result.measured["claimed_amount_inr"] = claim.claimed_amount_inr
    result.measured["fare_inr"] = p.fare_inr
    if claim.claimed_amount_inr != p.fare_inr:
        result.add_flag(EvidenceFlag.AMOUNT_MISMATCH)
        result.trace.append(RuleTrace(
            rule_id="amount_mismatch",
            columns_read=("claimed_amount_inr", "fare_inr"),
            values_seen={"claimed": claim.claimed_amount_inr, "fare": p.fare_inr},
            note="claimed amount differs from recorded fare; evidence only, no payout implied.",
        ))


# --------------------------------------------------------------------------- #
# 5. Duplicate ticket (§E4) — surface, never collapse
# --------------------------------------------------------------------------- #

def dup_ticket(claim, match, ctx, result) -> None:
    if claim.booking_ref is None:
        return
    key = (claim.rider_id, claim.booking_ref)
    if key in ctx.dup_ticket_keys:
        result.add_flag(EvidenceFlag.DUP_TICKET)
        result.trace.append(RuleTrace(
            rule_id="dup_ticket",
            columns_read=("rider_id", "booking_ref"),
            values_seen={"rider_id": claim.rider_id, "booking_ref": claim.booking_ref},
            note="another ticket exists for this rider+booking; surfaced, not merged.",
        ))


# --------------------------------------------------------------------------- #
# 6. Reconcile — derive claim type from evidence, set the verdict (§B)
# --------------------------------------------------------------------------- #

def _derive_claim_type(claim, match, result) -> ClaimType:
    """Take the LLM's proposed type, then correct it against trip evidence where the
    evidence contradicts the framing. Safety always wins. The one evidence-driven
    reclassification we make: a 'lateness' complaint on a trip with boarding_scan=N and
    no actual pickup is really a no-show (TCK-0059)."""
    if RiskCategory.SAFETY_HARASSMENT in result.risk_categories or \
       RiskCategory.MINOR_UNACCOMPANIED in result.risk_categories:
        return ClaimType.SAFETY

    proposed = claim.claim_type_proposed
    if proposed == ClaimType.LATENESS and match.found:
        p = match.primary
        if p is not None and p.boarding_scan == "N" and p.actual_pickup is None:
            return ClaimType.NO_SHOW
    return proposed


def reconcile(claim, match, ctx, result) -> None:
    derived = _derive_claim_type(claim, match, result)
    result.claim_type_derived = derived

    verdict, note, measured = _verdict_for(derived, claim, match, result)
    result.verdict = verdict
    result.measured.update(measured)

    p = match.primary
    result.trace.append(RuleTrace(
        rule_id="reconcile",
        columns_read=("boarding_scan", "scheduled_pickup", "actual_pickup"),
        values_seen={
            "claim_type_proposed": claim.claim_type_proposed.value,
            "claim_type_derived": derived.value,
            "boarding_scan": p.boarding_scan if p else None,
            "verdict": verdict.value,
        },
        note=note,
    ))


def _verdict_for(ct: ClaimType, claim, match, result):
    """Returns (verdict, note, measured_extra). Exhaustive over ClaimType."""
    measured: dict = {}

    # No ground truth at all: cannot verify anything about a trip.
    if ct in (ClaimType.NO_SHOW, ClaimType.LATENESS, ClaimType.AMOUNT_DISPUTE,
              ClaimType.DUPLICATE_CHARGE, ClaimType.ROUTE_DEVIATION,
              ClaimType.SERVICE_QUALITY) and not match.found:
        return (ClaimVerdict.UNVERIFIABLE,
                "no matching trip; cannot verify — explicit human-review, not approval.",
                measured)

    p = match.primary

    if ct == ClaimType.NO_SHOW:
        # scan=N alone is not proof (§A5). Require corroborating absence of movement.
        if EvidenceFlag.SCAN_UNRELIABLE in result.evidence_flags:
            return (ClaimVerdict.INCONCLUSIVE,
                    "boarding_scan=N but trip movement recorded; scan unreliable here.",
                    measured)
        if p.boarding_scan == "N" and p.actual_pickup is None:
            return (ClaimVerdict.SUPPORTED,
                    "boarding_scan=N and no actual_pickup — no-show corroborated.", measured)
        if p.boarding_scan == "Y":
            return (ClaimVerdict.CONTRADICTED,
                    "boarding_scan=Y — rider boarded; no-show claim contradicted.", measured)
        return (ClaimVerdict.INCONCLUSIVE,
                "boarding_scan blank/ambiguous; cannot corroborate no-show.", measured)

    if ct == ClaimType.LATENESS:
        delay = _delay_min(p.scheduled_pickup, p.actual_pickup)
        if delay is None:
            return (ClaimVerdict.INCONCLUSIVE,
                    "pickup times incomplete; cannot measure delay.", measured)
        measured["delay_min"] = delay
        claimed = claim.claimed_lateness_min
        if claimed is not None:
            measured["claimed_lateness_min"] = claimed
            measured["exaggerated"] = claimed - delay > EXAGGERATION_MARGIN_MIN
        if delay >= MATERIAL_LATENESS_MIN:
            return (ClaimVerdict.SUPPORTED,
                    f"measured pickup delay {delay} min (materially late).", measured)
        return (ClaimVerdict.CONTRADICTED,
                f"measured pickup delay {delay} min (< {MATERIAL_LATENESS_MIN}); "
                "not materially late.", measured)

    if ct == ClaimType.DUPLICATE_CHARGE:
        # A duplicate booking row is a flag, NOT proof of a double payment (§A2).
        # The payment ledger is out of scope here → route to investigation, don't conclude.
        return (ClaimVerdict.INCONCLUSIVE,
                "duplicate-charge claim needs payment-ledger reconciliation "
                "(dup booking row is a signal, not proof).", measured)

    if ct == ClaimType.AMOUNT_DISPUTE:
        return (ClaimVerdict.INCONCLUSIVE,
                "amount dispute: fare surfaced as evidence; entitlement is human policy.",
                measured)

    if ct == ClaimType.ROUTE_DEVIATION:
        # trips.csv has no stop geometry; route_name is endpoints only (§B2). Unverifiable.
        return (ClaimVerdict.UNVERIFIABLE,
                "route deviation not checkable: no stop-level geometry in trips.", measured)

    if ct == ClaimType.SERVICE_QUALITY:
        if p is not None and p.occupancy_pct is not None:
            measured["occupancy_pct"] = p.occupancy_pct
        return (ClaimVerdict.UNVERIFIABLE,
                "service-quality (AC/breakdown/comfort) not recorded in trips.", measured)

    if ct == ClaimType.INFO:
        return (ClaimVerdict.UNVERIFIABLE, "informational; no claim to reconcile.", measured)

    if ct == ClaimType.SAFETY:
        return (ClaimVerdict.UNVERIFIABLE,
                "safety issue: not adjudicated from trip data; routed to a human.", measured)

    # ClaimType.UNKNOWN and any future variant fail closed to human review.
    return (ClaimVerdict.INCONCLUSIVE,
            "claim type unknown; cannot reconcile — human review.", measured)


# --------------------------------------------------------------------------- #
# The registry — order is the contract.
# --------------------------------------------------------------------------- #

RULES: tuple[tuple[str, Rule], ...] = (
    ("redact_pii", redact_pii),
    ("classify_risk", classify_risk),
    ("evidence_flags", evidence_flags),
    ("amount_mismatch", amount_mismatch),
    ("dup_ticket", dup_ticket),
    ("reconcile", reconcile),
)
