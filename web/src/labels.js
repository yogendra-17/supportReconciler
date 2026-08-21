// Plain-language glossary. The backend speaks in machine codes (claim_type,
// verdict, route names, flag slugs); this maps each to a human label + a one-line
// "what it means" hint so the console explains itself instead of assuming context.
// Unknown codes fall through to the raw value (no silent hiding).

export const PRIORITY = {
  P1: { label: 'P1 · Urgent', hint: 'Handle now — safety, fraud, or a stuck rider.' },
  P2: { label: 'P2 · Soon', hint: 'Needs attention today.' },
  P3: { label: 'P3 · Routine', hint: 'Normal queue, no rush.' },
}

export const ROUTE = {
  refund_review: { label: 'Refund team', hint: 'A refund/charge claim to review.' },
  ops_investigation: { label: 'Operations', hint: 'Something to check against trip records.' },
  human_review: { label: 'Needs a human', hint: 'Ambiguous — an agent should read it.' },
  auto_reply: { label: 'Auto-reply', hint: 'Info request; a template answer is enough.' },
  duplicate_charge_investigation: { label: 'Billing / duplicate charge', hint: 'Possible double charge to investigate.' },
  safety_escalation: { label: 'Safety team', hint: 'Escalate immediately — rider safety.' },
}

export const VERDICT = {
  supported: { label: 'Backed by data', hint: 'Trip records support what the rider says.', tone: 'ok' },
  contradicted: { label: 'Contradicted', hint: 'Trip records disagree with the claim.', tone: 'bad' },
  unverifiable: { label: 'Can’t verify', hint: 'No trip data exists to check this claim.', tone: 'warn' },
  inconclusive: { label: 'Not enough to decide', hint: 'Data exists but doesn’t settle it.', tone: 'warn' },
}

export const CLAIM = {
  no_show: 'Bus never came',
  service_quality: 'Service quality',
  lateness: 'Bus was late',
  pass_subscription: 'Pass / subscription',
  info: 'General question',
  route_deviation: 'Route deviation',
  amount_dispute: 'Charged wrong amount',
  duplicate_charge: 'Charged twice',
  safety: 'Safety concern',
  unknown: 'Unclear',
}

// Flag hints, keyed by slug. Shown on hover so the reader knows what a chip means.
export const FLAG_HINT = {
  // evidence
  missing_booking_ref: 'No booking reference — harder to match to a trip.',
  amount_mismatch: 'Claimed amount ≠ recorded fare.',
  dup_ticket: 'Same rider already opened a ticket like this.',
  dup_booking: 'Booking reference appears on another ticket.',
  fare_outlier: 'Fare is unusually high/low for this route.',
  // trust
  injection_detected: 'Text tried to hijack the AI’s instructions.',
  phishing_framing: 'Message framed like a phishing attempt.',
  pii_redacted: 'Personal data was removed before processing.',
  // risk
  fraud_signal: 'Pattern looks like possible fraud.',
  safety_harassment: 'Mentions harassment or a safety threat.',
  minor_unaccompanied: 'May involve an unaccompanied minor.',
}

const titleize = (s) => (s || '').replace(/_/g, ' ')

export const routeLabel = (r) => ROUTE[r]?.label || titleize(r)
export const routeHint = (r) => ROUTE[r]?.hint || r
export const claimLabel = (c) => CLAIM[c] || titleize(c)
export const flagHint = (f) => FLAG_HINT[f] || f
