"""Production ModelClient backed by OpenAI. Lazy-imports `openai` so the package and
the hermetic test suite run with nothing installed.

Not exercised by the automated suite (no key in CI) — this is the swappable seam the
author drives in a manual live smoke test. Correctness of the extraction *logic*
(redaction, floor, parse/validate, risk union, fail-closed) is proven against a fake
ModelClient in tests; this class only turns (system, user) into a network call.

Config: temperature=0 for near-determinism, JSON response format so the model can
only emit an object, an explicit timeout, and no internal retry (the orchestrator
owns bounded retries). Transport/timeout errors propagate — the orchestrator catches
them and fails closed; this client never swallows an error into an empty success.
"""

from __future__ import annotations


class OpenAIClient:
    def __init__(self, model: str = "gpt-4o", timeout_s: float = 30.0,
                 api_key: str | None = None) -> None:
        try:
            from openai import OpenAI  # lazy: only needed in production
        except ImportError as e:
            raise RuntimeError(
                "openai package not installed; OpenAIClient is production-only. "
                "Tests use a fake ModelClient."
            ) from e
        self._client = OpenAI(api_key=api_key) if api_key else OpenAI()
        self._model = model
        self._timeout_s = timeout_s

    def complete(self, system: str, user: str) -> str:
        resp = self._client.chat.completions.create(
            model=self._model,
            temperature=0,
            response_format={"type": "json_object"},
            timeout=self._timeout_s,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        )
        content = resp.choices[0].message.content
        if content is None:
            # A structured-output call returning no content is a failure, not an empty
            # success — raise so the orchestrator fails closed.
            raise RuntimeError("OpenAI returned no message content")
        return content
