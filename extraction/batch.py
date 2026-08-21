"""Batch entry point — the runnable seam over the whole queue.

Wires the two stages the rest of this package builds:

    tickets.jsonl --extract--> [ExtractedClaim] --reconcile_batch--> [DispositionRecord]

and emits two JSONL artifacts: the dispositions (the recommendations a human acts on)
and the extraction audit (what each model call saw and said). Both are the
auditability trail from BRIEF.md part 3.

Extraction is per-ticket; reconciliation is corpus-aware (duplicate-ticket detection
in `build_context`), so ALL claims are extracted first, then reconciled as one batch.

`run_batch` takes an `extract_fn: (ticket) -> ExtractedClaim`, so the caller chooses
the source: `LLMExtractor(...).extract` in production, or the non-production
`tests.dev_extractor.extract` stub to run on the data with no model/key. The audit
log is read off the extractor when it exposes one.

CLI:
    python -m extraction.batch --extractor stub --out out/
    python -m extraction.batch --extractor llm --model gpt-4o --out out/   # needs a key
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass, field
from typing import Callable, Optional

from reconciler.engine import load_trips, reconcile_batch
from reconciler.schemas import DispositionRecord, ExtractedClaim

from .audit import ExtractionAudit
from .serialize import to_jsonable

ExtractFn = Callable[[dict], ExtractedClaim]


def load_tickets(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


@dataclass
class BatchResult:
    records: list[DispositionRecord]
    audits: list[ExtractionAudit] = field(default_factory=list)


def run_batch(tickets: list[dict], extract_fn: ExtractFn, snapshot,
              audits: Optional[list[ExtractionAudit]] = None) -> BatchResult:
    """Extract every ticket, then reconcile the batch. Deterministic given the claims:
    reconciliation adds no I/O and no model. `audits`, if the extractor exposes an
    `audit_log`, is carried through verbatim."""
    claims = [extract_fn(t) for t in tickets]
    records = reconcile_batch(claims, snapshot)
    return BatchResult(records=records, audits=list(audits or ()))


def _write_jsonl(path: str, rows: list) -> None:
    with open(path, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(to_jsonable(row), ensure_ascii=False))
            f.write("\n")


def _build_extractor(kind: str, model: str) -> tuple[ExtractFn, Optional[list]]:
    """Return (extract_fn, audit_log_ref). audit_log_ref is the live list the LLM
    extractor appends to, or None for the stub (which keeps no audit)."""
    if kind == "stub":
        from tests.dev_extractor import extract as stub_extract  # non-production
        return stub_extract, None
    if kind == "llm":
        from .extract import LLMExtractor
        from .openai_client import OpenAIClient
        extractor = LLMExtractor(OpenAIClient(model=model), model)
        return extractor.extract, extractor.audit_log
    raise ValueError(f"unknown extractor kind: {kind!r}")


def _summarize(result: BatchResult) -> dict:
    from collections import Counter
    routes = Counter(r.primary_route.value for r in result.records)
    prios = Counter(r.priority.value for r in result.records)
    fallbacks = sum(1 for a in result.audits if a.error is not None)
    pii = sum(1 for a in result.audits if a.pii_detected)
    return {
        "tickets": len(result.records),
        "by_route": dict(routes),
        "by_priority": dict(prios),
        "extraction_fallbacks": fallbacks,
        "pii_redacted": pii,
    }


def _load_dotenv() -> None:
    """Load a local .env (e.g. OPENAI_API_KEY) into the process env, if python-dotenv
    is installed. Best-effort and side-effect-free on import — only the CLI calls it,
    so the package and the hermetic test suite never depend on it."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv()


def main(argv: Optional[list[str]] = None) -> int:
    _load_dotenv()
    ap = argparse.ArgumentParser(description="Run extraction + reconciliation over a ticket queue.")
    ap.add_argument("--tickets", default="data/tickets.jsonl")
    ap.add_argument("--trips", default="data/trips.csv")
    ap.add_argument("--extractor", choices=("llm", "stub"), default="llm",
                    help="'llm' = OpenAI (needs a key); 'stub' = non-production keyword extractor")
    ap.add_argument("--model", default="gpt-4o")
    ap.add_argument("--out", default=None,
                    help="directory for dispositions.jsonl + extraction_audit.jsonl; "
                         "if omitted, prints a summary to stdout only")
    args = ap.parse_args(argv)

    tickets = load_tickets(args.tickets)
    snapshot = load_trips(args.trips)
    extract_fn, audit_ref = _build_extractor(args.extractor, args.model)

    result = run_batch(tickets, extract_fn, snapshot, audits=audit_ref)

    if args.out:
        os.makedirs(args.out, exist_ok=True)
        _write_jsonl(os.path.join(args.out, "dispositions.jsonl"), result.records)
        if result.audits:
            _write_jsonl(os.path.join(args.out, "extraction_audit.jsonl"), result.audits)

    json.dump(_summarize(result), sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
