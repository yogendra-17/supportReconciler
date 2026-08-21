"""FastAPI app — the support-agent triage console's backend.

Two jobs, kept separate:
  * BROWSE the already-computed queue (reads out/*.jsonl — no model, no cost). This is
    what the agent uses day to day.
  * TRIAGE a fresh ticket live (POST /api/triage) — runs extraction + reconciliation on
    a ticket handed in at request time. This is the live-debrief path (BRIEF.md:124) and
    the only endpoint that calls the model.

Nothing here decides anything: routes/verdicts/priorities come out of `reconciler`, the
claim + risk out of `extraction`. Responses are the existing dataclasses serialized by
`extraction.serialize.to_jsonable`.

This service is JSON-only — a standalone deployable. The UI is a separate Vite app
(`web/`) that talks to it over HTTP; in dev the Vite server proxies `/api`, in prod it
is served from its own origin (allowed via CORS below). Keeping them separate is the
production unit: the API can be consumed by the web app, another team, or an agent
without any of them sharing a process.

`create_app` is a factory so tests inject a fake extractor (no network). In production
the extractor is built lazily on first /api/triage call so the app boots (and serves the
browse endpoints) with no OPENAI key present.
"""

from __future__ import annotations

import json
import os
from typing import Callable, Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from extraction.serialize import to_jsonable
from reconciler.engine import load_trips, reconcile_batch
from reconciler.schemas import ExtractedClaim

ExtractFn = Callable[[dict], ExtractedClaim]

# Priority sort key for the queue: P1 first.
_PRIO_ORDER = {"P1": 0, "P2": 1, "P3": 2}

# Web origins allowed to call this API (comma-separated env override; default = Vite dev).
_CORS_ORIGINS = [o.strip() for o in
                 os.environ.get("CITYFLO_CORS_ORIGINS", "http://localhost:5173").split(",")
                 if o.strip()]


def _read_jsonl(path: str) -> list[dict]:
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def _summary_row(disp: dict) -> dict:
    """Compact row for the queue list — enough to triage without opening the ticket."""
    res = disp["result"]
    claim = disp.get("extracted_claim") or {}
    return {
        "ticket_id": disp["ticket_id"],
        "rider_id": disp["rider_id"],
        "priority": disp["priority"],
        "priority_source": disp["priority_source"],
        "primary_route": disp["primary_route"],
        "claim_type": res["claim_type_derived"],
        "verdict": res["verdict"],
        "risk_categories": res["risk_categories"],
        "trust_flags": res["trust_flags"],
        "evidence_flags": res["evidence_flags"],
        "summary": claim.get("summary", ""),
    }


def create_app(tickets_path: str = "data/tickets.jsonl",
               trips_path: str = "data/trips.csv",
               out_dir: str = "out",
               extract_fn: Optional[ExtractFn] = None,
               extract_fn_factory: Optional[Callable[[], ExtractFn]] = None) -> FastAPI:
    """Build the app.

    extract_fn: a ready extractor (tests inject a fake).
    extract_fn_factory: lazily builds the extractor on first /api/triage (production —
        so the app boots without a key). Ignored if extract_fn is given.
    """
    app = FastAPI(title="Cityflo triage API")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_CORS_ORIGINS,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )

    snapshot = load_trips(trips_path)
    tickets = {t["ticket_id"]: t for t in _read_jsonl(tickets_path)}
    dispositions = {d["ticket_id"]: d for d in _read_jsonl(os.path.join(out_dir, "dispositions.jsonl"))}
    audits = {a["ticket_id"]: a for a in _read_jsonl(os.path.join(out_dir, "extraction_audit.jsonl"))}

    # Lazily-resolved live extractor. Held in a dict so the closure can memoize it.
    _state: dict = {"extract_fn": extract_fn}

    def _get_extractor() -> ExtractFn:
        if _state["extract_fn"] is not None:
            return _state["extract_fn"]
        if extract_fn_factory is None:
            raise HTTPException(status_code=503,
                                detail="live extractor not configured (no model client)")
        _state["extract_fn"] = extract_fn_factory()
        return _state["extract_fn"]

    @app.get("/api/queue")
    def queue() -> dict:
        rows = [_summary_row(d) for d in dispositions.values()]
        rows.sort(key=lambda r: (_PRIO_ORDER.get(r["priority"], 9), r["ticket_id"]))
        from collections import Counter
        return {
            "count": len(rows),
            "by_priority": dict(Counter(r["priority"] for r in rows)),
            "by_route": dict(Counter(r["primary_route"] for r in rows)),
            "tickets": rows,
        }

    @app.get("/api/ticket/{ticket_id}")
    def ticket(ticket_id: str) -> dict:
        disp = dispositions.get(ticket_id)
        if disp is None:
            raise HTTPException(status_code=404, detail=f"no disposition for {ticket_id}")
        raw = tickets.get(ticket_id, {})
        # Redacted body only: the console shows the agent what the SYSTEM saw, keeping the
        # PII boundary consistent (the raw body never leaves ingestion).
        from extraction.redactor import redact
        red_body, _ = redact(raw.get("body", ""))
        return {
            "disposition": disp,
            "audit": audits.get(ticket_id),
            "ticket_meta": {
                "channel": raw.get("channel"),
                "created_at": raw.get("created_at"),
                "subject": raw.get("subject"),
                "booking_ref": raw.get("booking_ref"),
                "claimed_amount_inr": raw.get("claimed_amount_inr"),
                "redacted_body": red_body,
            },
        }

    @app.post("/api/triage")
    def triage(ticket_in: dict) -> dict:
        """Run extraction + reconciliation on a ticket supplied in the request body.
        The live path — the only endpoint that may call the model."""
        for k in ("ticket_id", "channel", "rider_id", "body"):
            if k not in ticket_in:
                raise HTTPException(status_code=422, detail=f"ticket missing required field: {k}")
        fn = _get_extractor()
        claim = fn(ticket_in)
        record = reconcile_batch([claim], snapshot)[0]
        return {"disposition": to_jsonable(record)}

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok", "tickets": len(dispositions)}

    return app


def _default_extractor_factory() -> ExtractFn:
    """Production factory: build the OpenAI-backed extractor on demand."""
    from extraction.extract import LLMExtractor
    from extraction.openai_client import OpenAIClient
    model = os.environ.get("CITYFLO_MODEL", "gpt-4o")
    return LLMExtractor(OpenAIClient(model=model), model).extract


# Module-level app for `uvicorn api.app:app`. Loads .env so the key is available when
# /api/triage is first hit.
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

app = create_app(extract_fn_factory=_default_extractor_factory)
