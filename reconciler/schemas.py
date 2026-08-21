"""The contract. Typed schemas shared by the LLM layer, the engine, and the API.

Stdlib only (dataclasses + enum) so the deterministic core runs with no install and
stays hermetic. A Pydantic edge can wrap these at the FastAPI/LLM boundary later —
same field names, additive.

Design invariants encoded here as *types*, per the operating manual (type > assert >
comment):

  1. There is no field anywhere that names an amount-to-pay or an executing action.
     `fare_inr` appears only as evidence. The system cannot represent "approve X".
  2. `claim_verdict` and `evidence_flags` are separate fields. Neither derives the
     other: a claim may be SUPPORTED while carrying AMOUNT_MISMATCH + DUP_BOOKING.
  3. `ReconciliationResult` carries no route. Routing is a separate policy layer that
     consumes this type. Rules never name a queue.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional


# --------------------------------------------------------------------------- #
# Enums — the vocabulary. Closed sets; exhaustive matching downstream.
# --------------------------------------------------------------------------- #

class ClaimType(str, Enum):
    """What the rider is claiming. The LLM *proposes* one; the engine re-derives it
    from trip columns before any verdict (the LLM's label may not steer a branch)."""
    NO_SHOW = "no_show"                 # bus never picked me up / skipped my stop
    LATENESS = "lateness"               # bus was N minutes late
    AMOUNT_DISPUTE = "amount_dispute"   # refund amount / wrong charge on a trip
    DUPLICATE_CHARGE = "duplicate_charge"  # charged twice for one booking
    PASS_SUBSCRIPTION = "pass_subscription"  # monthly-pass / subscription: auto-renewal,
                                             # expiry, pass-not-working-at-scan. Ground
                                             # truth is the pass ledger, NOT trips.csv —
                                             # engine has no routing arm yet, so this
                                             # fails closed to human_review (interim).
    ROUTE_DEVIATION = "route_deviation"    # driver took a different route
    SERVICE_QUALITY = "service_quality"    # AC off, breakdown, crowding, comfort
    INFO = "info"                       # "where is my bus", status question
    SAFETY = "safety"                   # harassment, minor unaccompanied, assault
    UNKNOWN = "unknown"                 # not classifiable from available signal


class ClaimVerdict(str, Enum):
    """Did operational evidence support the claim? Orthogonal to evidence_flags."""
    SUPPORTED = "supported"
    CONTRADICTED = "contradicted"
    UNVERIFIABLE = "unverifiable"     # no ground truth exists to check against
    INCONCLUSIVE = "inconclusive"     # ground truth exists but is defective/ambiguous


class EvidenceFlag(str, Enum):
    """Annotations on the *evidence itself*. Never a verdict; never counts against a
    rider on its own. Mostly defects in Cityflo's own ground truth."""
    CLOCK_ROLLBACK = "clock_rollback"            # actual_dropoff < actual_pickup (§A1)
    SCAN_UNRELIABLE = "scan_unreliable"          # scan=N yet trip movement exists (§A5)
    LEDGER_CONTRADICTION = "ledger_contradiction"  # approved but refund_amount=0 (§A4)
    OVER_REFUND = "over_refund"                  # refund_amount > fare (§A6)
    DUP_BOOKING = "dup_booking"                  # booking_ref has >1 trip row (§A2)
    FARE_OUTLIER = "fare_outlier"                # fare far outside the population (§A3)
    MISSING_BOOKING_REF = "missing_booking_ref"  # ticket carries no booking_ref
    TRIP_NOT_FOUND = "trip_not_found"            # booking_ref absent from trips (§E3)
    AMOUNT_MISMATCH = "amount_mismatch"          # claimed_amount != fare_inr (§B3)
    DUP_TICKET = "dup_ticket"                    # another ticket, same rider+booking (§E4)


class TrustFlag(str, Enum):
    """Trust-boundary events. Set by the risk/security stage; surfaced, never silent."""
    INJECTION_DETECTED = "injection_detected"    # body tries to instruct the system (§C)
    PHISHING_FRAMING = "phishing_framing"        # scare/scam framing around a claim (§C)
    PII_REDACTED = "pii_redacted"                # PII/PCI stripped before store/log/model


class RiskCategory(str, Enum):
    """Safety-relevant categories. Can only RAISE priority, never lower it."""
    SAFETY_HARASSMENT = "safety_harassment"
    MINOR_UNACCOMPANIED = "minor_unaccompanied"
    FRAUD_SIGNAL = "fraud_signal"


class RouteQueue(str, Enum):
    """Destination workflows. Each is a single-consumer seam another team owns."""
    SAFETY_ESCALATION = "safety_escalation"
    REFUND_REVIEW = "refund_review"
    DUPLICATE_CHARGE_INVESTIGATION = "duplicate_charge_investigation"
    OPS_INVESTIGATION = "ops_investigation"
    FINANCE_OPS_BACKLOG = "finance_ops_backlog"
    AUTO_REPLY = "auto_reply"
    HUMAN_REVIEW = "human_review"


class Priority(str, Enum):
    P1 = "P1"   # safety/fraud — human now
    P2 = "P2"   # money/consequential — human, normal SLA
    P3 = "P3"   # routine / informational


# --------------------------------------------------------------------------- #
# Trust-boundary inputs
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class RiskSignals:
    """LLM-produced risk read on untrusted body text. Advisory: may raise priority
    and set trust flags; may NOT set routing, approval, VIP, or resolution."""
    categories: tuple[RiskCategory, ...] = ()
    injection_suspected: bool = False
    phishing_suspected: bool = False
    pii_detected: bool = False        # edge stage redacts before store/log/model (§E2)
    rationale: str = ""


@dataclass(frozen=True)
class ExtractedClaim:
    """The LLM's structured read of one ticket. Output *about* untrusted text, so it
    is itself untrusted for control flow. The engine trusts it for `summary` and the
    candidate `booking_ref`/`claimed_amount_inr` (rider's own words), but re-derives
    `claim_type` from trip columns — `claim_type_proposed` is advisory only."""
    ticket_id: str
    channel: str
    rider_id: str
    summary: str
    claim_type_proposed: ClaimType = ClaimType.UNKNOWN
    booking_ref: Optional[str] = None
    claimed_amount_inr: Optional[float] = None
    claimed_lateness_min: Optional[int] = None   # "bus was N min late" if stated (§B1a)
    claimed_lateness_src: Optional[str] = None   # verbatim (redacted) snippet the number
                                                 # came from — human-readable provenance
    risk: RiskSignals = field(default_factory=RiskSignals)


@dataclass(frozen=True)
class TripRow:
    """One parsed row of trips.csv — operational ground truth. Times are None when the
    source cell was blank (cancelled / not recorded)."""
    booking_ref: str
    rider_id: str
    route_id: str
    route_name: str
    trip_date: str
    scheduled_pickup: Optional[datetime]
    actual_pickup: Optional[datetime]
    scheduled_dropoff: Optional[datetime]
    actual_dropoff: Optional[datetime]
    boarding_scan: str            # "Y" | "N" | "" — string, blank is meaningful
    occupancy_pct: Optional[int]
    fare_inr: Optional[float]
    refund_status: str            # none | requested | approved | rejected
    refund_amount_inr: Optional[float]
    device_id: str


@dataclass(frozen=True)
class TripMatch:
    """Result of joining a booking_ref to trips. May be 0, 1, or >1 rows.
    >1 rows is not an error — see BK-40133 (§A2); it is flagged, never collapsed."""
    booking_ref: Optional[str]
    rows: tuple[TripRow, ...]

    @property
    def found(self) -> bool:
        return len(self.rows) > 0

    @property
    def is_duplicate(self) -> bool:
        return len(self.rows) > 1

    @property
    def primary(self) -> Optional[TripRow]:
        """First matched row. Callers that care about duplicates must inspect `rows`;
        `primary` is a convenience for single-row facts (fare, route, scan)."""
        return self.rows[0] if self.rows else None


# --------------------------------------------------------------------------- #
# Rule tracing — the audit substrate
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class RuleTrace:
    """One rule's contribution, for reconstruction. Records what the rule READ (which
    ground-truth columns and their values) and what it concluded — so a human can
    replay the decision six months on."""
    rule_id: str
    columns_read: tuple[str, ...]
    values_seen: dict            # column -> value actually observed
    note: str


# --------------------------------------------------------------------------- #
# Boundary type: rules -> routing
# --------------------------------------------------------------------------- #

@dataclass
class ReconciliationResult:
    """Facts only. The output of the rule registry and the sole input to routing.
    Carries NO route and NO amount-to-pay. Rules append flags/trace; they never set a
    verdict twice — the reconcile stage sets `verdict` exactly once."""
    ticket_id: str
    rider_id: str
    booking_ref: Optional[str]
    claim_type_derived: ClaimType
    verdict: ClaimVerdict
    evidence_flags: list[EvidenceFlag] = field(default_factory=list)
    trust_flags: list[TrustFlag] = field(default_factory=list)
    risk_categories: list[RiskCategory] = field(default_factory=list)
    measured: dict = field(default_factory=dict)   # e.g. {"delay_min": 16, "fare_inr": 110}
    trace: list[RuleTrace] = field(default_factory=list)

    def add_flag(self, flag: EvidenceFlag) -> None:
        if flag not in self.evidence_flags:
            self.evidence_flags.append(flag)

    def add_trust_flag(self, flag: TrustFlag) -> None:
        if flag not in self.trust_flags:
            self.trust_flags.append(flag)

    def add_risk(self, cat: RiskCategory) -> None:
        if cat not in self.risk_categories:
            self.risk_categories.append(cat)


# --------------------------------------------------------------------------- #
# Final output: the audit record
# --------------------------------------------------------------------------- #

@dataclass
class DispositionRecord:
    """What the engine emits per ticket — the auditability artifact.

    Deliberately absent: any amount-to-pay, any approve/deny/execute action. The
    strongest signal the engine gives about money is `result.verdict` (a fact) plus
    the route. A human sets the amount and applies refund policy.
    """
    ticket_id: str
    rider_id: str
    booking_ref: Optional[str]
    result: ReconciliationResult
    primary_route: RouteQueue
    also_notify: list[RouteQueue] = field(default_factory=list)
    priority: Priority = Priority.P3
    priority_source: str = "policy"        # "policy" | "risk" — never "body"
    draft_reply: Optional[str] = None      # only when primary_route == AUTO_REPLY
    extracted_claim: Optional[ExtractedClaim] = None   # what the LLM saw/said
