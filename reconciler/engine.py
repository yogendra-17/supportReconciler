"""The pipeline. Loads an immutable trips snapshot, joins a claim to it, runs the
ordered rule registry, then the route policy, and emits a DispositionRecord.

Determinism guarantees:
  * the trips snapshot is loaded once and never mutated;
  * rules run in the fixed RULES order over a fresh result;
  * no wall clock, no RNG, no network, no LLM in this module.
Same (claim, snapshot) → same DispositionRecord, every time.
"""

from __future__ import annotations

import csv
import statistics
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable, Optional

from .rules import RULES, RuleContext
from .schemas import (
    ClaimType,
    ClaimVerdict,
    DispositionRecord,
    ExtractedClaim,
    ReconciliationResult,
    TripMatch,
    TripRow,
)

# A fare this many times the population median is treated as an outlier (§A3).
FARE_OUTLIER_FACTOR = 4


# --------------------------------------------------------------------------- #
# Parsing — trips.csv, at the trust boundary. Blank cells become None, not 0/"".
# --------------------------------------------------------------------------- #

def _dt(s: str) -> Optional[datetime]:
    s = (s or "").strip()
    if not s:
        return None
    # trips.csv timestamps are ISO-8601 with a +05:30 offset; fromisoformat handles it.
    return datetime.fromisoformat(s)


def _int(s: str) -> Optional[int]:
    s = (s or "").strip()
    return int(s) if s else None


def _float(s: str) -> Optional[float]:
    s = (s or "").strip()
    return float(s) if s else None


def _row_from_csv(d: dict) -> TripRow:
    return TripRow(
        booking_ref=d["booking_ref"].strip(),
        rider_id=d["rider_id"].strip(),
        route_id=d["route_id"].strip(),
        route_name=d["route_name"].strip(),
        trip_date=d["trip_date"].strip(),
        scheduled_pickup=_dt(d["scheduled_pickup"]),
        actual_pickup=_dt(d["actual_pickup"]),
        scheduled_dropoff=_dt(d["scheduled_dropoff"]),
        actual_dropoff=_dt(d["actual_dropoff"]),
        boarding_scan=(d["boarding_scan"] or "").strip(),
        occupancy_pct=_int(d["occupancy_pct"]),
        fare_inr=_float(d["fare_inr"]),
        refund_status=(d["refund_status"] or "").strip(),
        refund_amount_inr=_float(d["refund_amount_inr"]),
        device_id=d["device_id"].strip(),
    )


# --------------------------------------------------------------------------- #
# Immutable snapshot
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class TripSnapshot:
    """All trips, indexed by booking_ref (a ref may map to >1 row). Immutable."""
    by_booking: dict            # booking_ref -> tuple[TripRow, ...]
    fare_outlier_bookings: frozenset

    def match(self, booking_ref: Optional[str]) -> TripMatch:
        if booking_ref is None:
            return TripMatch(None, ())
        return TripMatch(booking_ref, self.by_booking.get(booking_ref, ()))


def load_trips(path: str) -> TripSnapshot:
    by_booking: dict[str, list[TripRow]] = defaultdict(list)
    fares: list[float] = []
    per_booking_fare: dict[str, float] = {}
    with open(path, newline="", encoding="utf-8") as f:
        for d in csv.DictReader(f):
            row = _row_from_csv(d)
            by_booking[row.booking_ref].append(row)
            if row.fare_inr is not None:
                fares.append(row.fare_inr)
                per_booking_fare[row.booking_ref] = row.fare_inr

    outliers = frozenset()
    if fares:
        med = statistics.median(fares)
        threshold = med * FARE_OUTLIER_FACTOR
        outliers = frozenset(bk for bk, fare in per_booking_fare.items()
                             if fare > threshold)

    frozen = {bk: tuple(rows) for bk, rows in by_booking.items()}
    return TripSnapshot(by_booking=frozen, fare_outlier_bookings=outliers)


# --------------------------------------------------------------------------- #
# Context (corpus-level facts) — computed once per batch
# --------------------------------------------------------------------------- #

def build_context(snapshot: TripSnapshot,
                  claims: Iterable[ExtractedClaim]) -> RuleContext:
    """Duplicate-ticket keys are a property of the ticket batch, not one ticket.
    A (rider_id, booking_ref) pair appearing on >1 ticket is a duplicate ticket (§E4)."""
    counts: dict[tuple, int] = defaultdict(int)
    for c in claims:
        if c.booking_ref is not None:
            counts[(c.rider_id, c.booking_ref)] += 1
    dup_keys = frozenset(k for k, n in counts.items() if n > 1)
    return RuleContext(
        dup_ticket_keys=dup_keys,
        fare_outlier_bookings=snapshot.fare_outlier_bookings,
    )


# --------------------------------------------------------------------------- #
# Pipeline
# --------------------------------------------------------------------------- #

def reconcile_one(claim: ExtractedClaim, snapshot: TripSnapshot,
                  ctx: RuleContext) -> DispositionRecord:
    match = snapshot.match(claim.booking_ref)

    # Fresh result; fail-closed defaults (INCONCLUSIVE / UNKNOWN) until a rule sets them.
    result = ReconciliationResult(
        ticket_id=claim.ticket_id,
        rider_id=claim.rider_id,
        booking_ref=claim.booking_ref,
        claim_type_derived=ClaimType.UNKNOWN,
        verdict=ClaimVerdict.INCONCLUSIVE,
    )

    for _rule_id, rule in RULES:
        rule(claim, match, ctx, result)

    from .routing import route_policy   # local import: engine → routing, never the reverse
    decision = route_policy(result)

    return DispositionRecord(
        ticket_id=claim.ticket_id,
        rider_id=claim.rider_id,
        booking_ref=claim.booking_ref,
        result=result,
        primary_route=decision.primary_route,
        also_notify=list(decision.also_notify),
        priority=decision.priority,
        priority_source=decision.priority_source,
        draft_reply=None,   # AUTO_REPLY drafting is the LLM layer's job, filled later
        extracted_claim=claim,
    )


def reconcile_batch(claims: list[ExtractedClaim],
                    snapshot: TripSnapshot) -> list[DispositionRecord]:
    ctx = build_context(snapshot, claims)
    return [reconcile_one(c, snapshot, ctx) for c in claims]
