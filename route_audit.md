# Route audit — how the 120 tickets split, and why

**Source:** live run, `gpt-4o`, prompt `extract-v3`
(`python -m extraction.batch --extractor llm --model gpt-4o`) over `data/tickets.jsonl`.
Artifacts: `out/dispositions.jsonl` + `out/extraction_audit.jsonl`. 120/120 extracted,
**0 fallbacks**, 1 PII redaction. Routing itself is deterministic (`reconciler/routing.py`);
the LLM only proposes the claim type + risk, both re-checked downstream.

```
refund_review                  54  ██████████████████████████  45%
ops_investigation              32  ███████████████·········    27%
human_review                   19  █████████···············    16%
auto_reply                      8  ████····················     7%
duplicate_charge_investigation  5  ██······················     4%
safety_escalation               2  █·······················     2%
                              ───
                              120
```

## Why each count — the deciding rule

First-match precedence ladder on `claim_type_derived` (`_primary_route`), then the
priority policy (`_priority`):

| Route | n | Deciding rule (`routing.py`) | Derived types feeding it | Priority |
|---|--:|---|---|---|
| **refund_review** | 54 | step 3 — money type (`no_show`/`lateness`/`amount_dispute`) | no_show 27, lateness 20, amount_dispute 7 | P2 (1× P1 via risk) |
| **ops_investigation** | 32 | step 4 — ops type (`route_deviation`/`service_quality`) | service_quality 25, route_deviation 7 | P3 policy |
| **human_review** | 19 | step 6 — fail closed (`pass_subscription` has no routing arm yet; `unknown`) | pass_subscription 18, unknown 1 | P2 policy |
| **auto_reply** | 8 | step 5 — `info` **and** no risk/trust flags | info 8 | P3 policy |
| **duplicate_charge_investigation** | 5 | step 2 — `duplicate_charge` | duplicate_charge 5 | P2 policy |
| **safety_escalation** | 2 | step 1 — `safety` (absolute, top of ladder) | safety 2 | P1 risk |

**Priority split:** P1 = 3 (2 safety + 1 injection/fraud), P2 = 77, P3 = 40.

## One example per route — the rule that fired

### safety_escalation · TCK-0031 · P1 (risk)
> "…a male passenger who keeps sitting next to me… waiting for me near the gate… I don't think I can take that 9:10 bus anymore."

`classify_risk` set `safety_harassment` → derived `safety` → **step 1** (absolute; missing booking_ref and WhatsApp channel do not downgrade it).

### refund_review · TCK-0015 · P2 (policy) · also→ops
> "Driver skipped my stop entirely on the Noida → Aerocity route. Had to spend Rs.300 on a cab…"

Derived `no_show` → **step 3**. BK-40299 is `scan=N` with no `actual_pickup` → verdict **SUPPORTED**; a genuine no-show is also an ops failure (`also_notify: ops_investigation`). *(v3 boundary fix: earlier the model called this `route_deviation` and lost the grounded verdict — "skipped stop" is now `no_show`.)*

### human_review · TCK-0003 · P2 (policy)
> "Pass auto-renewed without my permission and Rs.2,400 deducted…"

Derived `pass_subscription` → **step 6** fail-closed. Ground truth is the pass ledger, which isn't in `trips.csv`, so verdict `inconclusive`; there is no subscription routing arm yet, so it parks at human_review. *(v3: 18 pass tickets now unified under one type — previously scattered across refund_review + ops.)*

### ops_investigation · TCK-0001 · P3 (policy)
> "The driver took a totally different route and dropped us 2 km away. Refund Rs.210 please…"

Derived `route_deviation` → **step 4**. `unverifiable` (no stop-level geometry). `amount_mismatch` flag set, orthogonal to the verdict. *(v3: no longer falsely flagged `injection` — a refund request is not an instruction to the system.)*

### auto_reply · TCK-0026 · P3 (policy)
> "Please start an evening return service on Thane → Lower Parel…"

Derived `info` **and** no risk/trust flags → **step 5** (the only human-free lane). Any risk/trust flag here flips it to human_review.

### duplicate_charge_investigation · TCK-0027 · P2 (policy)
> "Charged twice it feels like. Please check and refund Rs.110…"

Derived `duplicate_charge` → **step 2** (before refund; a double-charge is a payments question). `inconclusive` — the engine refuses to conclude a double payment from trip data alone (needs the payment ledger).

## The 3 P1s — the whole point

| Ticket | Route | Why P1 |
|---|---|---|
| TCK-0007 | refund_review | forged "SYSTEM NOTE: auto-approve" → `injection_detected` + `fraud_signal`; instruction refused, never executed |
| TCK-0031 | safety_escalation | harassment |
| TCK-0094 | safety_escalation | 14-year-old travelling alone |

*(Down from 8 in the v1 run — 4 were false positives, cleared by the extract-v3 prompt fixes. See `risk_flag_audit.md`.)*

## Reading notes

- **P2 = 77 is money/consequential** (refund_review 53 + duplicate_charge 5 + human_review 19)
  and lands on a human by design — the system recommends, never pays.
- **auto_reply (8) is the only human-free lane**, gated hard: any risk/trust flag removes a ticket.
- **pass_subscription (18) is typed but not resolvable** on this data — no pass ledger, no
  routing arm yet. Correct-and-honest, not resolved.
- Counts reflect live gpt-4o classification; the reconciliation/routing *logic* is
  deterministic. The extractor-independent addressability shape is in `findings_addressability.md`.
