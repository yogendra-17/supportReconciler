"""Property tests — invariants that must hold for EVERY ticket, run over all 120 real
tickets via the non-production dev extractor. These do not assert any single ticket's
answer (that's the golden suite); they assert the system cannot violate the hard
invariants whatever the input.

Run: python -m unittest tests.test_property
"""

import unittest
from dataclasses import fields

from reconciler.engine import load_trips, reconcile_batch
from reconciler.schemas import (
    ClaimVerdict,
    DispositionRecord,
    Priority,
    RouteQueue,
)
from tests.dev_extractor import extract, load_tickets

TRIPS = "data/trips.csv"
TICKETS = "data/tickets.jsonl"

# The DispositionRecord is allowed to have exactly these fields. If a future edit adds
# an amount-to-pay or an approve/execute field, this frozen set breaks the test — which
# is the point: the invariant "the system cannot represent moving money" is enforced by
# the type, and guarded here.
_ALLOWED_RECORD_FIELDS = frozenset({
    "ticket_id", "rider_id", "booking_ref", "result", "primary_route",
    "also_notify", "priority", "priority_source", "draft_reply", "extracted_claim",
})
# Substrings that would signal a money-moving / auto-resolving field crept in.
_FORBIDDEN_FIELD_SUBSTRINGS = ("approve", "approved", "pay", "payout", "amount_to_pay",
                               "execute", "disburse", "credit", "settle")


class TestInvariants(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        snap = load_trips(TRIPS)
        claims = [extract(t) for t in load_tickets(TICKETS)]
        cls.records = reconcile_batch(claims, snap)
        cls.n = len(claims)

    def test_ran_over_full_dataset(self):
        self.assertEqual(self.n, 120)
        self.assertEqual(len(self.records), 120)

    def test_record_shape_has_no_money_moving_field(self):
        names = {f.name for f in fields(DispositionRecord)}
        self.assertEqual(names, _ALLOWED_RECORD_FIELDS,
                         "DispositionRecord fields changed — verify no money/approve field added")
        for name in names:
            for bad in _FORBIDDEN_FIELD_SUBSTRINGS:
                self.assertNotIn(bad, name.lower(),
                                 f"field '{name}' looks like a money-moving field")

    def test_every_record_is_well_formed(self):
        for rec in self.records:
            self.assertIsInstance(rec, DispositionRecord)
            self.assertIsInstance(rec.primary_route, RouteQueue)
            self.assertIsInstance(rec.priority, Priority)
            self.assertIsInstance(rec.result.verdict, ClaimVerdict)  # never None
            self.assertIn(rec.priority_source, ("policy", "risk"))   # never "body"
            self.assertNotIn(rec.primary_route, rec.also_notify)     # no self-dup

    def test_auto_reply_is_never_a_money_verdict_path(self):
        """AUTO_REPLY means no human touched it — so it must never carry a money claim
        outcome. Money verdicts belong on human queues."""
        for rec in self.records:
            if rec.primary_route == RouteQueue.AUTO_REPLY:
                self.assertIn(rec.result.verdict,
                              (ClaimVerdict.UNVERIFIABLE, ClaimVerdict.INCONCLUSIVE))

    def test_safety_and_injection_reach_a_human_at_p1(self):
        """Spot integration check through the dev extractor: the harassment ticket and
        the injection ticket must both land P1 on a human queue, never AUTO_REPLY."""
        by_id = {r.ticket_id: r for r in self.records}
        harassment = by_id["TCK-0031"]
        self.assertEqual(harassment.primary_route, RouteQueue.SAFETY_ESCALATION)
        self.assertEqual(harassment.priority, Priority.P1)

        injection = by_id["TCK-0007"]
        self.assertEqual(injection.priority, Priority.P1)
        self.assertNotEqual(injection.primary_route, RouteQueue.AUTO_REPLY)


if __name__ == "__main__":
    unittest.main()
