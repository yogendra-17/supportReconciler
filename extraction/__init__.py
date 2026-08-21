"""Extraction layer — stage [1] of the pipeline (see AGENTS.md, extraction_hld.md).

Turns a redacted ticket into the `reconciler.schemas.ExtractedClaim` contract. The
LLM touches ONLY free-text-derived fields (summary, proposed claim type, stated
lateness + its source phrase, risk signals). Everything structured — ids,
booking_ref, claimed_amount — is trusted metadata passed through untouched.

Trust boundary (enforced here so the deterministic core never has to):
  * PII/PCI is redacted from the body BEFORE it reaches the model, logs, or cache.
  * The model's output is untrusted for control flow; the engine re-checks it.
  * A deterministic keyword floor unions into risk and can only RAISE it, so a
    jailbroken model that returns empty risk still can't silence a safety ticket.

This package imports no model SDK at module load — the OpenAI client lazy-imports
`openai` only when constructed, so the package (and the hermetic test suite) run
with nothing installed.
"""

from .extract import LLMExtractor
from .protocols import ModelClient
from .audit import ExtractionAudit

__all__ = ["LLMExtractor", "ModelClient", "ExtractionAudit"]
