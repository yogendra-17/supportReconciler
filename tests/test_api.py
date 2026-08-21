"""API tests. Hermetic: a fake extract_fn stands in for the live model, and the browse
endpoints read the committed out/ artifacts.

Run: python -m unittest tests.test_api
"""

import os
import unittest

from fastapi.testclient import TestClient

from api.app import create_app
from reconciler.schemas import ClaimType, ExtractedClaim, RiskCategory, RiskSignals

_HAS_OUT = os.path.exists("out/dispositions.jsonl")


def _fake_extract(ticket: dict) -> ExtractedClaim:
    # Deterministic stand-in for the live model: flag safety if the body mentions it.
    body = (ticket.get("body") or "").lower()
    cats = (RiskCategory.SAFETY_HARASSMENT,) if "harass" in body else ()
    return ExtractedClaim(
        ticket_id=ticket["ticket_id"], channel=ticket["channel"], rider_id=ticket["rider_id"],
        summary=body[:80], claim_type_proposed=ClaimType.NO_SHOW,
        booking_ref=ticket.get("booking_ref"),
        risk=RiskSignals(categories=cats),
    )


class TestApi(unittest.TestCase):

    def setUp(self):
        self.client = TestClient(create_app(extract_fn=_fake_extract))

    @unittest.skipUnless(_HAS_OUT, "needs out/ artifacts from a batch run")
    def test_queue_sorted_p1_first(self):
        r = self.client.get("/api/queue")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["count"], len(body["tickets"]))
        prios = [t["priority"] for t in body["tickets"]]
        self.assertEqual(prios, sorted(prios, key={"P1": 0, "P2": 1, "P3": 2}.get))

    @unittest.skipUnless(_HAS_OUT, "needs out/ artifacts from a batch run")
    def test_ticket_detail_has_redacted_body_and_audit(self):
        r = self.client.get("/api/ticket/TCK-0031")
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertIn("redacted_body", d["ticket_meta"])
        self.assertEqual(d["disposition"]["ticket_id"], "TCK-0031")

    def test_ticket_404(self):
        self.assertEqual(self.client.get("/api/ticket/NOPE-9999").status_code, 404)

    def test_triage_live_path_runs(self):
        t = {"ticket_id": "NEW-1", "channel": "app", "rider_id": "R-1",
             "body": "a passenger keeps harassing me on the bus"}
        r = self.client.post("/api/triage", json=t)
        self.assertEqual(r.status_code, 200)
        disp = r.json()["disposition"]
        # fake flagged harassment → engine derives safety → escalation P1
        self.assertEqual(disp["primary_route"], "safety_escalation")
        self.assertEqual(disp["priority"], "P1")

    def test_triage_missing_field_422(self):
        r = self.client.post("/api/triage", json={"ticket_id": "X", "channel": "app"})
        self.assertEqual(r.status_code, 422)

    def test_triage_503_when_no_extractor(self):
        client = TestClient(create_app())  # no extract_fn, no factory
        r = client.post("/api/triage",
                        json={"ticket_id": "X", "channel": "app", "rider_id": "R", "body": "hi"})
        self.assertEqual(r.status_code, 503)


if __name__ == "__main__":
    unittest.main()
