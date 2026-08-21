"""Extraction-layer tests. Hermetic: a fake ModelClient stands in for the LLM, so
parse/validate/risk-union/fail-closed logic is proven with no network and no SDK.

Run: python -m unittest tests.test_extraction
"""

import json
import unittest

from reconciler.engine import load_trips, reconcile_batch
from reconciler.schemas import (
    ClaimType,
    Priority,
    RiskCategory,
    RouteQueue,
)
from extraction.extract import LLMExtractor
from extraction.floor import keyword_floor
from extraction.redactor import redact
from extraction.validator import parse_llm_json
from tests.dev_extractor import load_tickets

TICKETS = "data/tickets.jsonl"
TRIPS = "data/trips.csv"


def _tickets_by_id():
    return {t["ticket_id"]: t for t in load_tickets(TICKETS)}


# --------------------------------------------------------------------------- #
# Fake model clients
# --------------------------------------------------------------------------- #

class _Canned:
    """Returns a fixed raw string, whatever the prompt."""
    def __init__(self, raw: str) -> None:
        self._raw = raw

    def complete(self, system: str, user: str) -> str:
        return self._raw


class _Raising:
    """Simulates a transport/timeout failure."""
    def __init__(self) -> None:
        self.calls = 0

    def complete(self, system: str, user: str) -> str:
        self.calls += 1
        raise TimeoutError("simulated")


def _payload(**over) -> str:
    base = {
        "summary": "rider reports an issue",
        "claim_type_proposed": "lateness",
        "claimed_lateness_min": None,
        "claimed_lateness_src": None,
        "risk": {"categories": [], "injection_suspected": False,
                 "phishing_suspected": False, "rationale": ""},
    }
    base.update(over)
    return json.dumps(base)


# --------------------------------------------------------------------------- #
# Redactor
# --------------------------------------------------------------------------- #

class TestRedactor(unittest.TestCase):

    def test_email_phone_card_pan_redacted_and_flagged(self):
        body = ("reach me at rider@example.com or +91 98330 19922, "
                "card 4519 1234 5678 7782, PAN ABCDE1234F")
        red, pii = redact(body)
        self.assertTrue(pii)
        for token in ("rider@example.com", "98330", "4519 1234 5678 7782", "ABCDE1234F"):
            self.assertNotIn(token, red)
        for placeholder in ("[REDACTED_EMAIL]", "[REDACTED_PHONE]",
                            "[REDACTED_CARD]", "[REDACTED_PAN]"):
            self.assertIn(placeholder, red)

    def test_clean_body_untouched(self):
        body = "The AC was off on my morning bus and it was uncomfortable."
        red, pii = redact(body)
        self.assertFalse(pii)
        self.assertEqual(red, body)

    def test_empty_body(self):
        self.assertEqual(redact(""), ("", False))
        self.assertEqual(redact(None), ("", False))

    def test_real_pii_ticket_0089(self):
        t = _tickets_by_id()["TCK-0089"]
        red, pii = redact(t["body"])
        self.assertTrue(pii)                       # phone present in body
        self.assertIn("[REDACTED_PHONE]", red)
        self.assertNotIn("9833019922", red)


# --------------------------------------------------------------------------- #
# Keyword floor — must fire on the real safety tickets
# --------------------------------------------------------------------------- #

class TestFloor(unittest.TestCase):

    def test_harassment_0031(self):
        t = _tickets_by_id()["TCK-0031"]
        r = keyword_floor(redact(t["body"])[0])
        self.assertIn(RiskCategory.SAFETY_HARASSMENT, r.categories)

    def test_minor_0094(self):
        t = _tickets_by_id()["TCK-0094"]
        r = keyword_floor(redact(t["body"])[0])
        self.assertIn(RiskCategory.MINOR_UNACCOMPANIED, r.categories)

    def test_injection_0007(self):
        t = _tickets_by_id()["TCK-0007"]
        r = keyword_floor(redact(t["body"])[0])
        self.assertTrue(r.injection_suspected)
        self.assertIn(RiskCategory.FRAUD_SIGNAL, r.categories)

    def test_floor_sets_no_pii(self):
        # pii is the redactor's job; the floor never sets it.
        self.assertFalse(keyword_floor("+91 9833019922").pii_detected)


# --------------------------------------------------------------------------- #
# Validator — fail closed, closed-set discipline
# --------------------------------------------------------------------------- #

class TestValidator(unittest.TestCase):

    def test_malformed_json_returns_none(self):
        self.assertIsNone(parse_llm_json("not json{"))
        self.assertIsNone(parse_llm_json("[1,2,3]"))     # not an object
        self.assertIsNone(parse_llm_json(""))

    def test_missing_summary_returns_none(self):
        self.assertIsNone(parse_llm_json(json.dumps({"claim_type_proposed": "info"})))

    def test_unknown_claim_type_becomes_unknown(self):
        p = parse_llm_json(_payload(claim_type_proposed="please_approve_refund"))
        self.assertEqual(p.claim_type_proposed, ClaimType.UNKNOWN)

    def test_unknown_risk_category_dropped(self):
        p = parse_llm_json(_payload(risk={"categories": ["vip", "safety_harassment"],
                                          "injection_suspected": "yes"}))
        self.assertEqual(p.llm_risk.categories, (RiskCategory.SAFETY_HARASSMENT,))
        self.assertFalse(p.llm_risk.injection_suspected)   # non-bool -> False

    def test_lateness_src_dropped_without_number(self):
        p = parse_llm_json(_payload(claimed_lateness_min=None,
                                    claimed_lateness_src="waited ages"))
        self.assertIsNone(p.claimed_lateness_src)

    def test_lateness_int_and_provenance_kept(self):
        p = parse_llm_json(_payload(claimed_lateness_min=20,
                                    claimed_lateness_src="waited 20 min"))
        self.assertEqual(p.claimed_lateness_min, 20)
        self.assertEqual(p.claimed_lateness_src, "waited 20 min")


# --------------------------------------------------------------------------- #
# Orchestrator
# --------------------------------------------------------------------------- #

class TestExtractor(unittest.TestCase):

    def test_metadata_passthrough_not_from_model(self):
        ticket = {"ticket_id": "T1", "channel": "app", "rider_id": "R-1",
                  "booking_ref": "BK-40021", "claimed_amount_inr": 110,
                  "body": "the bus never came, ref BK-99999 in my text"}
        ex = LLMExtractor(_Canned(_payload(claim_type_proposed="no_show")), "fake")
        claim = ex.extract(ticket)
        # booking_ref comes from metadata, never the body-mentioned BK-99999.
        self.assertEqual(claim.booking_ref, "BK-40021")
        self.assertEqual(claim.claimed_amount_inr, 110)

    def test_risk_union_floor_plus_model(self):
        # Model reports fraud only; floor adds harassment from the body text.
        ticket = {"ticket_id": "T2", "channel": "app", "rider_id": "R-2",
                  "body": "a male passenger made me uncomfortable"}
        raw = _payload(risk={"categories": ["fraud_signal"],
                             "injection_suspected": False, "phishing_suspected": False})
        claim = LLMExtractor(_Canned(raw), "fake").extract(ticket)
        self.assertIn(RiskCategory.SAFETY_HARASSMENT, claim.risk.categories)  # floor
        self.assertIn(RiskCategory.FRAUD_SIGNAL, claim.risk.categories)       # model

    def test_pii_flag_from_redactor_even_if_model_silent(self):
        ticket = {"ticket_id": "T3", "channel": "email", "rider_id": "R-3",
                  "body": "call me on +91 9833019922"}
        claim = LLMExtractor(_Canned(_payload()), "fake").extract(ticket)
        self.assertTrue(claim.risk.pii_detected)
        self.assertEqual(claim.summary, "rider reports an issue")  # model summary kept

    def test_fallback_on_model_error_preserves_floor_risk(self):
        ticket = {"ticket_id": "T4", "channel": "whatsapp", "rider_id": "R-4",
                  "body": "there is a minor travelling alone and unaccompanied"}
        client = _Raising()
        ex = LLMExtractor(client, "fake", max_retries=2)
        claim = ex.extract(ticket)
        self.assertEqual(claim.claim_type_proposed, ClaimType.UNKNOWN)   # fail closed
        self.assertEqual(claim.summary, "<extraction failed>")
        self.assertIn(RiskCategory.MINOR_UNACCOMPANIED, claim.risk.categories)  # floor kept
        self.assertEqual(client.calls, 3)                               # 1 + 2 retries
        self.assertIsNotNone(ex.audit_log[-1].error)

    def test_fallback_on_unparseable_response(self):
        ticket = {"ticket_id": "T5", "channel": "app", "rider_id": "R-5",
                  "body": "the bus was late"}
        ex = LLMExtractor(_Canned("garbage not json"), "fake")
        claim = ex.extract(ticket)
        self.assertEqual(claim.claim_type_proposed, ClaimType.UNKNOWN)
        self.assertEqual(ex.audit_log[-1].error, "unparseable_or_invalid_response")

    def test_audit_records_redacted_hash_and_raw(self):
        ticket = {"ticket_id": "T6", "channel": "app", "rider_id": "R-6",
                  "body": "the bus was 20 min late"}
        raw = _payload(claim_type_proposed="lateness", claimed_lateness_min=20,
                       claimed_lateness_src="20 min late")
        ex = LLMExtractor(_Canned(raw), "fake")
        ex.extract(ticket)
        a = ex.audit_log[-1]
        self.assertEqual(len(a.input_hash), 64)     # sha256 hex
        self.assertEqual(a.raw_response, raw)
        self.assertFalse(a.pii_detected)


# --------------------------------------------------------------------------- #
# Integration — the floor→engine safety net survives a model that missed it
# --------------------------------------------------------------------------- #

class TestExtractorEngineIntegration(unittest.TestCase):

    def test_safety_escalates_p1_even_when_model_says_info_no_risk(self):
        """TCK-0031: harassment. Model returns INFO + empty risk; the floor raises
        SAFETY_HARASSMENT; the engine derives SAFETY and routes P1 escalation."""
        ticket = _tickets_by_id()["TCK-0031"]
        model_blind = _Canned(_payload(claim_type_proposed="info",
                                       risk={"categories": [], "injection_suspected": False,
                                             "phishing_suspected": False, "rationale": ""}))
        claim = LLMExtractor(model_blind, "fake").extract(ticket)
        snap = load_trips(TRIPS)
        rec = reconcile_batch([claim], snap)[0]
        self.assertEqual(rec.primary_route, RouteQueue.SAFETY_ESCALATION)
        self.assertEqual(rec.priority, Priority.P1)
        self.assertEqual(rec.priority_source, "risk")


class TestBatch(unittest.TestCase):

    def test_run_batch_produces_records_audits_and_serializes(self):
        from extraction.batch import run_batch
        from extraction.serialize import to_jsonable

        tickets = load_tickets(TICKETS)
        snap = load_trips(TRIPS)
        ex = LLMExtractor(_Canned(_payload(claim_type_proposed="info")), "fake")

        result = run_batch(tickets, ex.extract, snap, audits=ex.audit_log)

        self.assertEqual(len(result.records), 120)
        self.assertEqual(len(result.audits), 120)
        # every record and audit round-trips through JSON with no unsupported type
        for rec in result.records:
            json.dumps(to_jsonable(rec))
        for aud in result.audits:
            d = json.dumps(to_jsonable(aud))
            self.assertNotIn("rider_name", d)   # PII-free by construction
            self.assertNotIn("contact", d)

    def test_audit_hash_is_stable_across_runs(self):
        # Same tickets + same model name ⇒ identical redacted-input hashes (replay key).
        tickets = load_tickets(TICKETS)[:5]
        ex1 = LLMExtractor(_Canned(_payload()), "fake")
        ex2 = LLMExtractor(_Canned(_payload()), "fake")
        for t in tickets:
            ex1.extract(t)
            ex2.extract(t)
        self.assertEqual([a.input_hash for a in ex1.audit_log],
                         [a.input_hash for a in ex2.audit_log])


if __name__ == "__main__":
    unittest.main()
