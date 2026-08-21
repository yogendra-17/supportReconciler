"""The extraction audit record — step [h]. The reconstruction trail for stage [1].

For any ExtractedClaim the engine later acts on, a human must be able to replay what
the model saw and said: the exact model + prompt version, a hash of the redacted
input (never the raw PII-bearing body), the raw response, and the assembled claim.
The redacted-input hash doubles as a content cache key — same ticket + same prompt
version + same model ⇒ identical extraction, replayable and cheap.

Only the REDACTED body is hashed/stored. Raw PII never lands in the audit trail
(invariant 2). `error` is set when the model call or parse failed and the claim is
the fail-closed fallback.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Optional

from reconciler.schemas import ExtractedClaim, RiskCategory


def content_hash(prompt_version: str, model: str, redacted_body: str) -> str:
    """Stable key over the inputs that determine the model's output. sha256 hex."""
    h = hashlib.sha256()
    h.update(prompt_version.encode("utf-8"))
    h.update(b"\x00")
    h.update(model.encode("utf-8"))
    h.update(b"\x00")
    h.update((redacted_body or "").encode("utf-8"))
    return h.hexdigest()


@dataclass(frozen=True)
class ExtractionAudit:
    ticket_id: str
    model: str
    prompt_version: str
    input_hash: str                       # hash of the REDACTED body (no raw PII)
    pii_detected: bool                    # did the redactor strip anything
    floor_categories: tuple[RiskCategory, ...]  # what the deterministic floor raised
    raw_response: Optional[str]           # model's raw text; None if the call failed
    claim: ExtractedClaim                 # the assembled contract output
    error: Optional[str] = None           # set iff the fail-closed fallback was used
