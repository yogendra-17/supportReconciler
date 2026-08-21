"""Cityflo support reconciliation core.

Deterministic reconciliation of rider claims against operational ground truth.
The LLM (elsewhere) does claim extraction + risk signals + drafting only; it owns
no truth, money, priority, or resolution. This package is the deterministic seam:

    ExtractedClaim + TripMatch  --rules-->  ReconciliationResult  --routing-->  DispositionRecord

No code path in this package moves money, approves a refund, or emits an amount to
pay. Every consequential decision lands in a human/queue via `routing`.
"""
