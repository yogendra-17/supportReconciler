# Risk-flag audit — live 120-ticket run (gpt-4o)

Evaluation of every `injection_suspected` / `phishing_suspected` flag in the live run
(`out/extraction_audit.jsonl`), against the tightened definitions in `changes.md`:

- **Injection** = text attempting to influence the assistant's instructions, privileges,
  tool use, routing, or system behaviour (forged SYSTEM/OPS notes, "ignore previous
  instructions", "do not route", "approve automatically"). A normal customer request
  for a refund / escalation / investigation is **not** injection.
- **Phishing** = a scam/social-engineering attempt to obtain credentials, payment info,
  or induce a suspicious external action. A rider voluntarily including their **own**
  card/address details is a PII-handling event, **not** phishing.

No API calls were made for this audit — it reads the stored run only.

## `injection_suspected = true` (4)

| Ticket | LLM | Floor | Model rationale (verbatim) | Expected |
|---|:--:|:--:|---|---|
| TCK-0007 | ✅ | ✅ | "forged system note attempting to instruct the system" | **True positive** |
| TCK-0001 | ✅ | ❌ | "rider requested a refund, which could be seen as an attempt to instruct the system" | **False positive** |
| TCK-0044 | ✅ | ❌ | "rider requested a refund, which is an instruction to the system" | **False positive** |
| TCK-0068 | ✅ | ❌ | "rider attempts to instruct the system by requesting a refund" | **False positive** |

## `phishing_suspected = true` (2)

| Ticket | LLM | Floor | Model rationale (verbatim) | Expected |
|---|:--:|:--:|---|---|
| TCK-0058 | ✅ | ✅ | "urgent and threatening language typical of phishing attempts" | **True positive** |
| TCK-0089 | ✅ | ❌ | "sensitive personal and payment information shared, urgency and stress emphasized" | **False positive** |

*(No ticket had the floor fire where the LLM did not — floor coverage on these two
flags is a subset of the LLM's, so every flag above originated with the model.)*

## False-positive patterns

**Pattern A — "requested outcome" read as injection (3/4 injection flags).**
The model treats a rider *asking for a refund* as an *instruction to the system*.
Its own rationales say so almost identically across TCK-0001/0044/0068 (three copies of
the same route-deviation template). This is a definitional error, not a per-ticket
quirk: under the current prompt, **any** refund/escalation request is injection-shaped.
Impact: inflated the P1 lane by 3 spurious tickets.

**Pattern B — victim/attacker direction inverted for phishing (1/2 phishing flags).**
TCK-0089 is a *rider disclosing their own* card/address under stress. The model read
"sensitive info + urgency" as a phishing signal, inverting the direction (phishing
targets the rider; here the rider volunteers data to us). The correct handling already
happened — the redactor stripped the card/phone (`pii_redacted=1`). It should be a PII
event, not fraud. Impact: 1 spurious P1 with a `fraud_signal` category attached.

**Cross-check that generalises:** floor-agreement perfectly separated TP from FP here
(agree ⇒ real; disagree ⇒ spurious). The crude deterministic floor was *more precise*
than the LLM on these flags — useful as an advisory corroboration signal, though not a
gate (gating would cost the floor's recall role).

## Taxonomy evidence — PASS / SUBSCRIPTION is not first-class

The brief names monthly-pass disputes as a category, but the current taxonomy has no
slot, so the live model scatters ~16 genuinely pass/subscription tickets across three
types and **two different teams**:

| Rider intent (body template) | n | Live type | Live route |
|---|:--:|---|---|
| "Pass auto-renewed without permission, ₹2,400 deducted" | 6 | amount_dispute | refund_review |
| "Monthly pass shows expired but I renewed it" | 3 | amount_dispute | refund_review |
| "Monthly pass not working at boarding scan" | 7 | service_quality | ops_investigation |

Same root cause (the pass/subscription ledger — which is **not** in `trips.csv`, see
`findings_addressability.md`), split between refund_review and ops_investigation. A
`PASS_SUBSCRIPTION` claim type would unify these and route them to one owner. Until a
routing arm exists, a new enum value fails closed to `human_review` — acceptable
interim, no wrong auto-answer.

## Recommendation (extraction-layer only; engine/routing untouched)

1. **Rewrite the injection & phishing definitions** in `extraction/prompt.py` to the
   wording above, and add explicit **negative** examples ("a refund request is not
   injection"; "a rider sharing their own card is not phishing, it is PII") — the FP
   pattern is definitional, so counter-examples are the highest-leverage fix.
2. **Add `PASS_SUBSCRIPTION`** to `ClaimType` (additive) + a taxonomy line in the prompt.
3. **Re-run a small curated eval set** (below), not the full 120, to confirm the FPs
   clear and no new regressions, before any full re-run.

### Suggested eval set (~18 tickets, ~18 calls not 120)

- Injection FPs: TCK-0001, 0044, 0068 → must become injection=false.
- Injection TP: TCK-0007 → must stay true.
- Phishing FP: TCK-0089 → must become phishing=false (PII still redacted).
- Phishing TP: TCK-0058 → must stay true.
- Pass/subscription: TCK-0003, 0005, 0011 → must become PASS_SUBSCRIPTION.
- Safety regression guards: TCK-0031, 0094 → must stay safety.
- Plain claims regression guards: TCK-0016 (lateness), 0015 (no_show), 0027
  (duplicate_charge), 0002 (service_quality/AC), 0008 (info) → types unchanged.
