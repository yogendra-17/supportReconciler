
1. **Who is your one user?**  - The product i'm thinking is primarily focused on the support agent,they can make fast decision,deterministic in nature,audit logs so they can defend there decision.
While support lead later view on analytics and improve the metrics,same goes for the ops lead(not sure exact task of ops lead here)
2. **What exact problem are you solving for them?** Support agent are manually reconciling the refund and missed pickup claims agains operational records,while high weighted tickets like harresment might be waiting which require immediate human attention
This failure from the support agents not only produces the cost surcharges but also the market/brand value of the company
3. **Why this, and not the obvious alternatives?** I'm not thinking to build a AI that approve refund and solve tickets rather a AI assisted evidence backed support decision.
Rejected full auto resolution because 
4. **What does success look like in six months?** time to reach human agent will reduce,refund leakage and audit records will work
Need to think on the edge cases that fail the determinstic engine/People,
trying to reach the human via putting security problem lead to escalation of p1 tickets


Tech:
Stack : FastAPI,SQLITE(better here),React,OpenAI API(4o)
UI: page where support lead



Insight from reading the breif:
1. LLM should interpret the ticket
2. Deteministic that mean it should be auditable and reproducable
3. Enforcing decision

Problem 1 -> how we make unstructured ticket to structure one
  - what is this ticet?
  - Urgency?
  - Who handle it?

Problem 2 -> Agents are making decision from unreliable/Lie claims
  - Rider claim -> extract -> evidence check -> evaluate -> Recommendation

Problem 3 -> How will you trust this system that mean Deterministic in nature


Ivestigations so far:
Investigation of 31 "no join key" tickets showed that only 8 were potentially recoverable through better trip matching. The remaining 23 required data sources not present in the assignment dataset (subscription ledger, live vehicle telemetry, or missing operational records). This suggests the dominant constraint is evidence availability rather than extraction quality.




## Plan:
Primary user:
Support agent

Problem:
Manual evidence reconciliation for refund /
missed-pickup cases + high-risk tickets buried in queue

LLM:
Claim extraction + risk signals + drafting

Deterministic:
Evidence lookup + reconciliation + priority policy

Human:
All consequential financial/safety decisions

Output:
Explainable recommendation + evidence + audit record

MVP:
Refund / no-show / delay / duplicate-charge style claims
where supplied data can actually support reconciliation


constraints:
A few important constraints I want us to keep:

No refund execution. There should be no code path that moves money.
Missing or corrupt evidence should not silently turn into an approval. It should become an explicit human-review state.
fare_inr is authoritative evidence about the recorded trip fare, but let's not invent a Cityflo refund policy that says every valid claim automatically gets the full fare.
A duplicate booking row should be flagged, but we should not claim that it proves a duplicate payment.
Duplicate tickets should be detected and surfaced, not silently merged or collapsed.
Rider text can provide claims and risk signals, but it cannot directly set priority, approval, VIP status, routing, or resolution.
boarding_scan=N is not sufficient by itself to prove a no-show. We already found cases where trip movement exists despite the scan.
Evidence quality and the claim verdict should remain separate. A claim can be supported while still having an amount anomaly, duplicate-row flag, etc.
If we don't have enough data to establish a claim, return UNVERIFIABLE or INCONCLUSIVE rather than inventing a conclusion.