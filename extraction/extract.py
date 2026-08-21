"""Orchestrator — wires steps [a]–[h] into one `extract(ticket) -> ExtractedClaim`.

Order (extraction_hld.md):
  [a] redact          deterministic; owns pii_detected
  [b] keyword floor   deterministic; risk it can only ADD
  [c] build prompt    fence the redacted body as untrusted data
  [d] model call      bounded retries, then fail closed
  [e] parse+validate  fail closed to None on any structural problem
  [f] merge risk      union(floor, llm); pii_detected from [a]
  [g] assemble        metadata passthrough + validated LLM fields + merged risk
  [h] audit           append an ExtractionAudit (redacted-hash, raw, claim)

Fail-closed guarantee: a model error/timeout or an unparseable response yields an
UNKNOWN claim carrying the floor's risk (so safety still escalates) and routes to a
human downstream — never a fabricated clean claim, never an exception out of here.
"""

from __future__ import annotations

from typing import Optional

from reconciler.schemas import (
    ClaimType,
    ExtractedClaim,
    RiskCategory,
    RiskSignals,
)

from .audit import ExtractionAudit, content_hash
from .floor import keyword_floor
from .prompt import PROMPT_VERSION, SYSTEM_PROMPT, build_user_content
from .protocols import ModelClient
from .redactor import redact
from .validator import ParsedLLM, parse_llm_json

_FALLBACK_SUMMARY = "<extraction failed>"


def _merge_risk(floor: RiskSignals, llm: RiskSignals, pii_detected: bool) -> RiskSignals:
    """Union of floor and model risk. The floor can only RAISE: an OR on the booleans
    and a union on categories. pii_detected comes from the redactor, not either input."""
    cats: list[RiskCategory] = list(floor.categories)
    for c in llm.categories:
        if c not in cats:
            cats.append(c)
    return RiskSignals(
        categories=tuple(cats),
        injection_suspected=floor.injection_suspected or llm.injection_suspected,
        phishing_suspected=floor.phishing_suspected or llm.phishing_suspected,
        pii_detected=pii_detected,
        rationale=llm.rationale,
    )


class LLMExtractor:
    """Production extractor. Implements the Extractor shape `extract(ticket)`.
    Records one ExtractionAudit per call in `self.audit_log`."""

    def __init__(self, model_client: ModelClient, model_name: str,
                 max_retries: int = 2) -> None:
        # max_retries is ADDITIONAL attempts after the first (total = 1 + max_retries).
        if max_retries < 0:
            raise ValueError("max_retries must be >= 0")
        self._client = model_client
        self._model = model_name
        self._max_retries = max_retries
        self.audit_log: list[ExtractionAudit] = []

    def extract(self, ticket: dict) -> ExtractedClaim:
        # [a] redact — before anything else touches the body.
        redacted_body, pii_detected = redact(ticket.get("body", "") or "")
        # [b] deterministic floor over the redacted text.
        floor = keyword_floor(redacted_body)
        # [c] prompt.
        user = build_user_content(ticket, redacted_body)

        # [d] model call with bounded retries; no sleep-based backoff.
        raw: Optional[str] = None
        err: Optional[str] = None
        for _attempt in range(self._max_retries + 1):
            try:
                raw = self._client.complete(SYSTEM_PROMPT, user)
                err = None
                break
            except Exception as e:  # transport/timeout/etc — retry, then fail closed
                err = f"{type(e).__name__}: {e}"
                raw = None

        # [e] parse + validate (only if the call returned something).
        parsed: Optional[ParsedLLM] = parse_llm_json(raw) if raw is not None else None
        if raw is not None and parsed is None and err is None:
            err = "unparseable_or_invalid_response"

        # [f]+[g] assemble — either from validated fields or the fail-closed fallback.
        if parsed is not None:
            risk = _merge_risk(floor, parsed.llm_risk, pii_detected)
            claim = self._assemble(ticket, parsed.summary, parsed.claim_type_proposed,
                                   parsed.claimed_lateness_min,
                                   parsed.claimed_lateness_src, risk)
        else:
            # Fallback: keep the floor's risk (safety still escalates), UNKNOWN type
            # (routes to human), PII flag preserved. Never a clean claim.
            risk = _merge_risk(floor, RiskSignals(), pii_detected)
            claim = self._assemble(ticket, _FALLBACK_SUMMARY, ClaimType.UNKNOWN,
                                   None, None, risk)

        # [h] audit — redacted-body hash only; raw response for replay.
        self.audit_log.append(ExtractionAudit(
            ticket_id=claim.ticket_id,
            model=self._model,
            prompt_version=PROMPT_VERSION,
            input_hash=content_hash(PROMPT_VERSION, self._model, redacted_body),
            pii_detected=pii_detected,
            floor_categories=floor.categories,
            raw_response=raw,
            claim=claim,
            error=err,
        ))
        return claim

    @staticmethod
    def _assemble(ticket: dict, summary: str, claim_type: ClaimType,
                  lateness: Optional[int], lateness_src: Optional[str],
                  risk: RiskSignals) -> ExtractedClaim:
        """Metadata is authoritative: ids / booking_ref / amount come straight from the
        ticket, never from the model or the body (invariant 5)."""
        return ExtractedClaim(
            ticket_id=ticket["ticket_id"],
            channel=ticket["channel"],
            rider_id=ticket["rider_id"],
            summary=summary,
            claim_type_proposed=claim_type,
            booking_ref=ticket.get("booking_ref"),
            claimed_amount_inr=ticket.get("claimed_amount_inr"),
            claimed_lateness_min=lateness,
            claimed_lateness_src=lateness_src,
            risk=risk,
        )
