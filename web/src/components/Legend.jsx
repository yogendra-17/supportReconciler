import React from 'react'
import { PRIORITY, ROUTE, VERDICT } from '../labels.js'

// Plain-language reference so a first-time reader knows what every word means.
export default function Legend() {
  return (
    <>
      <h2 style={{ margin: '0 0 4px' }}>What the words mean</h2>
      <p className="muted" style={{ marginTop: 0 }}>
        Each ticket is a rider message. The system reads it, checks it against trip
        records, and suggests where it should go. Nothing is auto-decided — an agent confirms.
      </p>

      <div className="legend">
        <h3 style={{ marginTop: 0 }}>Priority — how urgent</h3>
        <dl>
          {Object.values(PRIORITY).map((p) => (
            <React.Fragment key={p.label}><dt>{p.label}</dt><dd>{p.hint}</dd></React.Fragment>
          ))}
        </dl>
      </div>

      <div className="legend">
        <h3 style={{ marginTop: 0 }}>Verdict — does trip data back the claim?</h3>
        <dl>
          {Object.values(VERDICT).map((v) => (
            <React.Fragment key={v.label}><dt>{v.label}</dt><dd>{v.hint}</dd></React.Fragment>
          ))}
        </dl>
      </div>

      <div className="legend">
        <h3 style={{ marginTop: 0 }}>Route — which team handles it</h3>
        <dl>
          {Object.values(ROUTE).map((r) => (
            <React.Fragment key={r.label}><dt>{r.label}</dt><dd>{r.hint}</dd></React.Fragment>
          ))}
        </dl>
      </div>

      <p className="muted">
        <b>Flags</b> are hints, not judgements — hover any chip to see what it means.
        Evidence flags note data gaps, trust flags note suspicious text, risk flags escalate.
      </p>
    </>
  )
}
