"""The seam between the extraction orchestration and whatever calls the model.

`ModelClient` is the one swappable piece: given a system prompt and a user payload,
return the model's raw text response (expected to be JSON per the prompt). The
orchestrator (extract.py) does redaction, the floor, parsing, validation, risk
union, assembly and audit around it — none of which depend on the provider.

Tests inject a fake ModelClient returning canned JSON, so parse/validate/union
logic is exercised hermetically with no network and no SDK installed. Production
uses `extraction.openai_client.OpenAIClient`.
"""

from __future__ import annotations

from typing import Protocol


class ModelClient(Protocol):
    def complete(self, system: str, user: str) -> str:
        """Return the model's raw response text. Raise on transport/timeout errors —
        the orchestrator catches, retries a bounded number of times, then fails
        closed. Implementations MUST NOT swallow errors into an empty success."""
        ...
