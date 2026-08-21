# Cityflo Support Reconciliation & Decision-Support Platform

> Take-home — Senior Product Engineer

An LLM extraction layer feeds a deterministic reconciliation engine; a human agent executes the call. No code path moves money or sets priority from rider text.

---

## 1. Product Memo

**One user — the Support Agent.** The frontline agent working an undifferentiated ticket queue. Leads and ops want macro analytics; we deliberately didn't build for them. The agent is where manual spreadsheet lookups cause delay and refund leakage.

**Problem.** Agents manually reconcile refund and missed-pickup claims against operational records while high-risk tickets (harassment, unaccompanied minors) sit in the same queue. Cost: over-approved refunds (40% of refund claims ask for more than the recorded fare) and safety liability when P1 incidents don't reach a human fast.

**Why this, not the alternatives.**
- *Not full auto-resolution* — 57% of tickets need data sources that don't exist in `trips.csv` (subscription ledgers, live GPS, IoT logs). An autonomous agent would hallucinate approvals. Rider text also carries prompt injection (`TCK-0007`), phishing framing (`TCK-0058`), and scan-contradicted no-show claims (`TCK-0025`).
- *Not generic High/Low classifiers* — the bottleneck is the evidence lookup, not the label.
- *This works* — LLM reads text → engine verifies against `trips.csv` → agent reviews pre-computed evidence and executes. Low-risk info tickets auto-reply.

**Success in six months.** Zero approved refunds exceeding `fare_inr`; P1 safety incidents always reach a human. *Quiet-fail signal:* agent override rate >15% — means the evidence surface isn't trusted (extraction drift or stale rules).

---

## 2. Architecture

```mermaid
flowchart TD
    subgraph Untrusted["UNTRUSTED — Rider Input"]
        TICKETS["tickets.jsonl · free-text"]
    end
    subgraph Trusted["TRUSTED — Ground Truth"]
        TRIPS["trips.csv · fares, scans"]
    end
    REDACT["Edge Redactor · strip PII/PCI"]
    EXTRACT["LLM Extractor · advisory claim + risk"]
    JOIN["Trip Join · booking_ref → snapshot"]
    RULES["Rule Registry · no-show · lateness · fares · dup"]
    ROUTE["Routing · Safety P1 absolute, never from body"]
    WORK["Agent Workbench · human executes, full audit trace"]

    TICKETS --> REDACT --> EXTRACT --> JOIN
    TRIPS --> JOIN --> RULES --> ROUTE --> WORK

    style Untrusted fill:#2d0000,color:#ff9999,stroke:#ff4444
    style Trusted fill:#002200,color:#99ffaa,stroke:#44ff66
```

Seam: everything left of the join is untrusted advisory input; the engine trusts only `trips.csv`. Risk is monotonic-up (rule floor ∪ LLM) — the model can raise risk, never lower it.

---

## 3. What the Data Shows

Findings from the current audit (`route_audit.md`, `risk_flag_audit.md`, `findings_addressability.md`):

- **Addressability:** engine reconciles ~22% of tickets from `trips.csv` alone, ~29% with a human confirming the join. **57% are blocked by missing data systems** — subscription ledgers, GPS, IoT logs. Better extraction doesn't move this; it's a data-integration gap.
- **40% of refund claims** ask above the recorded fare. Engine caps every recommendation at `fare_inr`.
- **8 of 14 no-show claims** are contradicted by `boarding_scan=Y` — but the scanner is fallible (two `scan=N` rows have real pickup/dropoff), so we annotate, never auto-deny.
- **81% of body-text routes disagree with `trips.csv`** — a templating artifact, not fraud. Routes resolve from `booking_ref`, never body text.

---

## 4. How to Run

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # set OPENAI_API_KEY=sk-... for live runs
```

**Tests (no API key):**
```bash
.venv/bin/python -m unittest    # 44 tests
```

**Batch over the ticket queue:**
```bash
# no key — stub extractor, exercises engine logic
python -m extraction.batch --extractor stub --out out/
# live — GPT-4o (needs OPENAI_API_KEY)
python -m extraction.batch --extractor llm --model gpt-4o --out out/
```
Defaults: `--tickets data/tickets.jsonl --trips data/trips.csv`. Writes `out/dispositions.jsonl` (verdict, route, evidence flags, rule trace) and `out/extraction_audit.jsonl` (model id, input hash, redaction log). Omit `--out` for a stdout summary only.

**Workbench:**
```bash
.venv/bin/uvicorn api.app:app --port 8000    # JSON API
cd web && npm install && npm run dev         # React UI (Vite), proxies /api → :8000
```

---

## 5. Where I Disagreed with the AI

Six concrete points where my judgment diverged from what the model wanted to do, and why.

**LLM claim types should not drive decisions.**
Tempting to use the model's classification directly — I concluded verdicts, routing, and priority must be derived deterministically from `trips.csv`. The model's role is reading rider language, not controlling outcomes.

**The real bottleneck was evidence availability, not classification accuracy.**
After auditing the dataset, ~57% of tickets couldn't be verified with available data. The problem was missing data systems (subscription ledgers, GPS, IoT), not AI capability. This led to explicit `UNVERIFIABLE` outcomes instead of forcing a prediction.

**The model over-detected prompt injection.**
In a live run, ordinary refund requests were flagged as injection attempts — the model interpreted *"please refund me"* as instructing the system. I disagreed with this framing and tightened the prompt definition to restrict injection signals to genuine command-injection patterns.

**The model confused PII exposure with phishing.**
A rider sharing their own card or contact details was flagged as a phishing attempt. I treated this as a data-protection issue, not a fraud attempt. Correct action: redact, not escalate.

**The deterministic keyword floor outperformed the model on risk precision.**
The floor correctly identified genuine injection/phishing tickets; the model generated several false positives alongside them. This reinforced keeping deterministic safeguards as the authoritative gate for safety-related classifications.

**The taxonomy was incomplete.**
Monthly-pass and subscription issues were scattering across refund and operational categories. Rather than forcing them into existing buckets, I proposed a dedicated `PASS_SUBSCRIPTION` claim type.

---

## Deliverables

| Component | Location |
|---|---|
| Typed schema contract | `reconciler/schemas.py` |
| Deterministic engine | `reconciler/engine.py`, `reconciler/rules.py` |
| Routing policy | `reconciler/routing.py` |
| LLM extraction layer | `extraction/` |
| Batch runner | `extraction/batch.py` |
| FastAPI backend | `api/app.py` |
| Support Agent UI | `web/` |
| Decision + extraction audit trails | `out/dispositions.jsonl`, `out/extraction_audit.jsonl` |
| Golden + property + API tests | `tests/` |
