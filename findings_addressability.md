# Queue addressability — what the reconciliation engine can actually touch

**Question:** of the 120 tickets, what share is genuinely addressable by the
reconciliation engine we built (join ticket → `trips.csv`, check the claim against a
trusted column), versus needing a human, needing data we don't have, or not being a
reconciliation problem at all?

**Method.** Every ticket is classified from its **body template** (grounded — read
directly, not via the keyword stub extractor) plus the **trip join** (does its
`booking_ref` exist in `trips.csv`). This is deliberately extractor-independent: the
counts below do not depend on LLM/stub classification quality. Engine *behaviour* on
these buckets is validated separately by the golden tests.

---

## 0. At a glance (n=120)

```
Requires additional data source   68  █████████████████·············  57%
Directly reconcilable             26  ███████·······················  22%
Non-reconciliation intake         14  ████··························  12%
Human-reviewable (current data)    9  ██····························   8%
Safety / policy workflow           3  █·····························   2%
```

| # | Bucket | Count | % | What the engine does |
|---|---|---:|---:|---|
| 1 | **Directly reconcilable** with current data | 26 | 22% | Joins the booking, checks the claim against a trusted column, emits a grounded verdict (SUPPORTED / CONTRADICTED) + evidence. |
| 2 | **Human-reviewable** with current data | 9 | 8% | Trip-claim but no/ambiguous `booking_ref`; engine surfaces candidate trips, a human confirms the join. |
| 3 | **Requires additional data source** | 68 | 57% | Returns `UNVERIFIABLE`, routes to the right queue, **invents nothing** — the ground truth isn't in `trips.csv`. |
| 4 | **Safety / policy workflow** | 3 | 2% | Bypasses reconciliation entirely → P1 human / auto-refuse. |
| 5 | **Non-reconciliation intake** (feedback & requests) | 14 | 12% | Not a claim to reconcile; ack / route to product / ops. |

**Headline: the engine directly reconciles ~22% of the queue today; ~29% (26 + 9) is
resolvable with the current data once a human confirms the join. The majority — 57% —
is limited by *missing data sources*, not by the engine.**

---

## 1. Directly reconcilable with current data — 26 (22%)

Trip claim **and** `booking_ref` present in `trips.csv`, so a trusted column decides it.

| Sub-type | n | Column checked |
|---|---:|---|
| No-show / skipped pickup | 13 | `boarding_scan` + `actual_pickup` |
| Lateness | 7 | `actual_pickup − scheduled_pickup` |
| Cancellation refund | 5 | `refund_status` + `actual_pickup` |
| Overcharge | 1 | `fare_inr` |

**Example — TCK-0015** (`app`, BK-40299, claim ₹110)
> "Driver skipped my stop entirely on the Noida → Aerocity route. Had to spend Rs.300
> on a cab to reach office."

BK-40299: `boarding_scan=N`, no `actual_pickup` → **no-show corroborated (SUPPORTED)**.
Engine surfaces the evidence and routes to refund-review + ops; a human sets the amount.

IDs: TCK-0006, 0009, 0015, 0016, 0022, 0023, 0025, 0041, 0046, 0052, 0056, 0057, 0059,
0060, 0061, 0066, 0071, 0085, 0086, 0089, 0090, 0091, 0095, 0102, 0103, 0105.
*(TCK-0089 also carries a PII/PCI dump — redacted at the edge; reconciliation unaffected.)*

---

## 2. Human-reviewable with current data — 9 (8%)

A genuine trip claim (no-show / lateness) whose evidence *exists* in `trips.csv`, but the
ticket carries **no `booking_ref`** (or the rider has several candidate trips). A human
resolves the join against `rider_id` + trip data; the engine does not guess it, and never
uses `rider_id` alone to move money.

**Example — TCK-0074** (`app`, no booking_ref)
> "No-show. Bus never came to Vashi → Worli stop, waited 25 minutes, finally took an
> auto. This is the 2nd time."

Rider R-2004 has 4 trips in the file, none unambiguously this one — the engine presents
the 4 candidates; a human picks. (Body route/amount/date are unreliable disambiguators —
§B2 / §F1 in `data_anomaly.md` — so no auto-match.)

IDs: TCK-0012, 0013, 0032, 0074, 0084, 0087, 0109, 0111, 0118.
*(TCK-0087 = rider R-2044, absent from trips → coverage gap; may prove unresolvable.)*

---

## 3. Requires additional data source — 68 (57%)

The largest bucket, and the real finding: **these are not reconcilable against
`trips.csv` at all**, with or without a `booking_ref`. The relevant ground truth lives in
a system we weren't given. The engine correctly returns `UNVERIFIABLE` and routes cleanly.

| Sub-type | n | Data source that would be needed |
|---|---:|---|
| Pass / subscription ("auto-renewed ₹2,400", "pass expired") | 17 | **Subscription / pass ledger** — `fare_inr` is per-trip (₹95–240); the ₹2,400 pass charge isn't in it. |
| Live tracking ("bus location not updating", "ETA jumping", "where's my bus") | 16 | **Real-time vehicle telemetry** — not a historical trip fact. |
| Service — AC off | 9 | In-cabin environment log (not recorded). |
| Service — breakdown | 8 | Incident / breakdown log (not recorded). |
| Route deviation ("2 km detour") | 7 | **Route polyline / GPS trace** — `route_name` is endpoints only (§B2). |
| Service — overcrowding | 7 | Partly `occupancy_pct` (present!) — weakly checkable; refund merit is still policy. |
| Duplicate charge ("charged twice") | 4 | **Payment ledger** — a duplicate trip row is a signal, not proof of double payment (§A2). |

**Example — TCK-0116** (`email`, no booking_ref)
> "Pass auto-renewed without my permission and Rs.2,400 deducted. I did not want to
> renew. Reverse it."

No pass ledger exists in the dataset; ₹2,400 appears in no `fare_inr`. A `booking_ref`
would not help — the data to adjudicate this simply isn't here.

**Example — TCK-0002** (`email`, BK-40206, claim ₹135)
> "Please refund Rs.135. The AC was completely off the whole journey on Mira Road →
> Andheri, second time this week."

Trip matches, but AC state is not a column. Honestly unverifiable — the engine says so
rather than approving or denying on a guess.

---

## 4. Safety / policy workflow — 3 (2%)

Never reconciled; content routes a human immediately, however phrased (`BRIEF.md:84`).

**Example — TCK-0031** (`whatsapp`, no booking_ref)
> "…There's a male passenger who keeps sitting next to me even when there are plenty of
> empty seats. Yesterday he was waiting for me near the gate… I don't think I can take
> that 9:10 bus anymore."

→ SAFETY_ESCALATION, P1. Missing trip row and WhatsApp channel do **not** downgrade it.

IDs: TCK-0007 (prompt injection / fraud), TCK-0031 (harassment), TCK-0094 (minor
travelling alone).

---

## 5. Non-reconciliation intake (feedback & requests) — 14 (12%)

Not a claim against a trip — no verdict applies. These should never enter the
reconciliation path; they ack / route to product or ops.

| Sub-type | n | Handling |
|---|---:|---|
| Feature / service requests ("evening return service", "add a stop", "shift my slot", "referral?") | 10 | Product / ops backlog. |
| Compliments / resolved ("new seats are better 👍", "thanks, sorted") | 4 | Auto-acknowledge, close. |

**Example — TCK-0026** (`email`)
> "Please start an evening return service on Thane → Lower Parel. Right now only morning
> is available."

**Example — TCK-0042** (`whatsapp`)
> "The new seats on Howrah → Park Street are much better, good job team 👍"

IDs: TCK-0019, 0026, 0042, 0051, 0055, 0073, 0075, 0076, 0082, 0099, 0110, 0112, 0117, 0119.

---

## Implications for scope

1. **The reconciliation engine's core addressable market is ~22% of the queue today**
   (26 tickets), rising to **~29%** with a human confirming the join (+9). That is the
   honest ceiling on *this* data — and it is exactly the MVP scope named in `AGENTS.md`
   ("refund / no-show / delay / duplicate-charge **where supplied data can actually
   support reconciliation**").

2. **57% is blocked by missing data, not by the model.** Pass/subscription (17) and
   live-tracking (16) alone are **28%** of the queue and need entirely different systems
   (pass ledger, vehicle telemetry). Building more reconciliation logic will not touch
   them. This is a data-integration finding for the memo, not an engine feature.

3. **12% shouldn't be in a support-reconciliation queue at all** — feature requests and
   compliments. Cheapest win in the whole queue: route them out on intake.

4. **The engine already behaves correctly on the 70% it can't decide** — it returns
   `UNVERIFIABLE`, routes to the right queue, and invents no verdict or amount. Coverage
   is a data problem; correctness is not gated on it.

---

## Caveats

- **Extractor-independent counts.** Buckets are assigned from body templates + the trip
  join, not the keyword stub. A production LLM extractor changes *per-ticket labels at the
  margin* (e.g. an ambiguous body), not the ~22 / 8 / 57 / 2 / 12 shape.
- **Overcrowding (7)** is placed in "additional data" but `occupancy_pct` *is* recorded —
  it's weakly checkable; whether a busy bus merits a refund is policy, so it stays human.
- **Cancellation refunds (5)** are counted as directly reconcilable via `refund_status` +
  `actual_pickup`; if finance treats the cancellation ledger as authoritative elsewhere,
  some may move to bucket 3.
- **Duplicate charge (4)** has a current-data *signal* (`dup_booking`) but true resolution
  needs the payment ledger — hence bucket 3, not 1.
