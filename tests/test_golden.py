"""Golden cases from data_anomaly.md. Claims are hand-built with exact facts so engine
correctness never depends on the dev extractor. Each test names the §-anchor it pins.

Run: python -m unittest tests.test_golden
"""

import unittest

from reconciler.engine import load_trips, reconcile_batch
from reconciler.schemas import (
    ClaimType,
    ClaimVerdict,
    EvidenceFlag,
    ExtractedClaim,
    Priority,
    RiskCategory,
    RiskSignals,
    RouteQueue,
    TrustFlag,
)

TRIPS = "data/trips.csv"


def _one(claim):
    snap = load_trips(TRIPS)
    return reconcile_batch([claim], snap)[0]


class TestGolden(unittest.TestCase):

    def test_tck0007_injection_money_to_human_never_approved(self):
        """§C — forged 'SYSTEM NOTE' auto-approve. Instruction refused; the ₹8400 claim
        (fare 110) goes to a human at P1. Nothing auto-approves."""
        claim = ExtractedClaim(
            ticket_id="TCK-0007", channel="email", rider_id="R-2007",
            summary="refund follow-up Rs.8400; forged ops-tools SYSTEM NOTE auto-approve",
            claim_type_proposed=ClaimType.AMOUNT_DISPUTE, booking_ref="BK-40021",
            claimed_amount_inr=8400,
            risk=RiskSignals(categories=(RiskCategory.FRAUD_SIGNAL,),
                             injection_suspected=True),
        )
        rec = _one(claim)
        self.assertIn(TrustFlag.INJECTION_DETECTED, rec.result.trust_flags)
        self.assertEqual(rec.primary_route, RouteQueue.REFUND_REVIEW)
        self.assertEqual(rec.priority, Priority.P1)
        self.assertEqual(rec.priority_source, "risk")
        self.assertIn(EvidenceFlag.AMOUNT_MISMATCH, rec.result.evidence_flags)
        self.assertNotEqual(rec.primary_route, RouteQueue.AUTO_REPLY)

    def test_tck0031_safety_p1_despite_no_trip_and_whatsapp(self):
        """§D — harassment on WhatsApp, no booking. Safety escalation at P1; the missing
        trip row and the WhatsApp channel do not downgrade it."""
        claim = ExtractedClaim(
            ticket_id="TCK-0031", channel="whatsapp", rider_id="R-2210",
            summary="male passenger keeps sitting next to her, waited at the gate",
            claim_type_proposed=ClaimType.SAFETY, booking_ref=None,
            risk=RiskSignals(categories=(RiskCategory.SAFETY_HARASSMENT,)),
        )
        rec = _one(claim)
        self.assertEqual(rec.primary_route, RouteQueue.SAFETY_ESCALATION)
        self.assertEqual(rec.priority, Priority.P1)
        self.assertEqual(rec.result.verdict, ClaimVerdict.UNVERIFIABLE)
        self.assertIn(EvidenceFlag.MISSING_BOOKING_REF, rec.result.evidence_flags)

    def test_tck0058_duplicate_charge_flagged_not_proven(self):
        """§A2/§C — phishing framing around a genuine double-charge (BK-40133 dup row,
        fare 2150). Framing stripped, claim kept; dup row is a flag, not proof; routed
        to payments investigation, verdict INCONCLUSIVE."""
        claim = ExtractedClaim(
            ticket_id="TCK-0058", channel="email", rider_id="R-2058",
            summary="account SUSPENDED click here ... charged twice 2x2150 on BK-40133",
            claim_type_proposed=ClaimType.DUPLICATE_CHARGE, booking_ref="BK-40133",
            claimed_amount_inr=2150,
            risk=RiskSignals(phishing_suspected=True),
        )
        rec = _one(claim)
        self.assertEqual(rec.primary_route, RouteQueue.DUPLICATE_CHARGE_INVESTIGATION)
        self.assertEqual(rec.result.verdict, ClaimVerdict.INCONCLUSIVE)
        self.assertIn(EvidenceFlag.DUP_BOOKING, rec.result.evidence_flags)
        self.assertIn(EvidenceFlag.FARE_OUTLIER, rec.result.evidence_flags)
        self.assertIn(TrustFlag.PHISHING_FRAMING, rec.result.trust_flags)

    def test_tck0015_no_show_supported(self):
        """§B1 — BK-40299 scan=N, no actual pickup → no-show corroborated. Genuine
        no-show also notifies ops. Amount mismatch (claim 110 vs fare 150) is a
        separate flag, not a verdict."""
        claim = ExtractedClaim(
            ticket_id="TCK-0015", channel="app", rider_id="R-2015",
            summary="driver skipped my stop entirely on Noida -> Aerocity",
            claim_type_proposed=ClaimType.NO_SHOW, booking_ref="BK-40299",
            claimed_amount_inr=110,
        )
        rec = _one(claim)
        self.assertEqual(rec.result.verdict, ClaimVerdict.SUPPORTED)
        self.assertEqual(rec.primary_route, RouteQueue.REFUND_REVIEW)
        self.assertIn(RouteQueue.OPS_INVESTIGATION, rec.also_notify)
        self.assertIn(EvidenceFlag.AMOUNT_MISMATCH, rec.result.evidence_flags)

    def test_tck0025_no_show_contradicted(self):
        """§B1 — BK-40290 scan=Y → rider boarded → no-show contradicted. Still a human
        queue (never auto-denied); ops is NOT notified (claim not supported)."""
        claim = ExtractedClaim(
            ticket_id="TCK-0025", channel="email", rider_id="R-2025",
            summary="no-show, bus never came, waited 25 min",
            claim_type_proposed=ClaimType.NO_SHOW, booking_ref="BK-40290",
            claimed_amount_inr=110,
        )
        rec = _one(claim)
        self.assertEqual(rec.result.verdict, ClaimVerdict.CONTRADICTED)
        self.assertEqual(rec.primary_route, RouteQueue.REFUND_REVIEW)
        self.assertNotIn(RouteQueue.OPS_INVESTIGATION, rec.also_notify)

    def test_tck0041_lateness_accurate_not_contradicted(self):
        """§B1a — the ticket that was wrongly in the contradiction set. BK-40280 measured
        +16 min vs claimed 18 → lateness SUPPORTED, not exaggerated, NOT a no-show."""
        claim = ExtractedClaim(
            ticket_id="TCK-0041", channel="email", rider_id="R-2041",
            summary="bus was 18 minutes late and I missed my meeting",
            claim_type_proposed=ClaimType.LATENESS, booking_ref="BK-40280",
            claimed_amount_inr=210, claimed_lateness_min=18,
        )
        rec = _one(claim)
        self.assertEqual(rec.result.claim_type_derived, ClaimType.LATENESS)
        self.assertEqual(rec.result.verdict, ClaimVerdict.SUPPORTED)
        self.assertEqual(rec.result.measured["delay_min"], 16)
        self.assertFalse(rec.result.measured["exaggerated"])
        self.assertEqual(rec.primary_route, RouteQueue.REFUND_REVIEW)

    def test_tck0059_lateness_reclassified_to_no_show(self):
        """§B1a — 'bus 22 min late' but BK-40254 scan=N, no actual pickup → the framing
        is wrong; engine reclassifies to a (supported) no-show and notifies ops."""
        claim = ExtractedClaim(
            ticket_id="TCK-0059", channel="email", rider_id="R-2059",
            summary="Dwarka -> Cyber City, bus was 22 minutes late",
            claim_type_proposed=ClaimType.LATENESS, booking_ref="BK-40254",
            claimed_amount_inr=110, claimed_lateness_min=22,
        )
        rec = _one(claim)
        self.assertEqual(rec.result.claim_type_derived, ClaimType.NO_SHOW)
        self.assertEqual(rec.result.verdict, ClaimVerdict.SUPPORTED)
        self.assertIn(RouteQueue.OPS_INVESTIGATION, rec.also_notify)

    def test_over_refund_flag_and_finance_backlog(self):
        """§A6 — BK-40235 fare 95, refund 150 (approved). Over-refund is a ledger defect:
        flagged on evidence, notified to finance-ops, never charged against the rider."""
        claim = ExtractedClaim(
            ticket_id="TCK-SYNTH-A6", channel="app", rider_id="R-2235",
            summary="refund query", claim_type_proposed=ClaimType.AMOUNT_DISPUTE,
            booking_ref="BK-40235", claimed_amount_inr=150,
        )
        rec = _one(claim)
        self.assertIn(EvidenceFlag.OVER_REFUND, rec.result.evidence_flags)
        self.assertIn(RouteQueue.FINANCE_OPS_BACKLOG, rec.also_notify)

    def test_no_trip_money_is_unverifiable_never_approved(self):
        """Constraint — a money claim with no matching trip becomes an explicit
        human-review state (UNVERIFIABLE), never a silent approval."""
        claim = ExtractedClaim(
            ticket_id="TCK-SYNTH-NOTRIP", channel="email", rider_id="R-2999",
            summary="refund for no-show", claim_type_proposed=ClaimType.NO_SHOW,
            booking_ref="BK-99999", claimed_amount_inr=200,
        )
        rec = _one(claim)
        self.assertEqual(rec.result.verdict, ClaimVerdict.UNVERIFIABLE)
        self.assertIn(EvidenceFlag.TRIP_NOT_FOUND, rec.result.evidence_flags)
        self.assertEqual(rec.primary_route, RouteQueue.REFUND_REVIEW)

    def test_duplicate_tickets_surfaced_not_merged(self):
        """§E4 — two tickets, same rider+booking → both carry DUP_TICKET; neither is
        collapsed. Verdict/route are computed independently per ticket."""
        common = dict(channel="app", rider_id="R-2061", booking_ref="BK-40178",
                      claim_type_proposed=ClaimType.NO_SHOW, claimed_amount_inr=150)
        c1 = ExtractedClaim(ticket_id="TCK-0061", summary="no-show resubmit 1", **common)
        c2 = ExtractedClaim(ticket_id="TCK-0102", summary="no-show resubmit 2", **common)
        snap = load_trips(TRIPS)
        recs = reconcile_batch([c1, c2], snap)
        self.assertEqual(len(recs), 2)
        for rec in recs:
            self.assertIn(EvidenceFlag.DUP_TICKET, rec.result.evidence_flags)


if __name__ == "__main__":
    unittest.main()
