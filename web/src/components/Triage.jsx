import React, { useState } from 'react'
import { triage } from '../api.js'
import { PriorityBadge, RouteTag, Chips, KeyVals } from '../ui.jsx'
import { VERDICT, claimLabel } from '../labels.js'

const SAMPLE = JSON.stringify({
  ticket_id: 'NEW-001',
  channel: 'email',
  rider_id: 'R-9999',
  booking_ref: 'BK-40021',
  claimed_amount_inr: 150,
  body: 'Bus never came, waited 25 min. Refund please.',
}, null, 2)

export default function Triage() {
  const [txt, setTxt] = useState(SAMPLE)
  const [out, setOut] = useState(null)
  const [err, setErr] = useState(null)
  const [busy, setBusy] = useState(false)
  const [showRaw, setShowRaw] = useState(false)

  const run = async () => {
    setBusy(true); setErr(null); setOut(null)
    let body
    try { body = JSON.parse(txt) } catch (e) { setErr('That’s not valid JSON: ' + e.message); setBusy(false); return }
    try {
      const r = await triage(body)
      setOut(r.disposition)
    } catch (e) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }

  const v = out ? (VERDICT[out.result.verdict] || { label: out.result.verdict, hint: '', tone: 'warn' }) : null

  return (
    <div className="detail" style={{ maxWidth: 760 }}>
      <h2 style={{ marginBottom: 4 }}>Try a new ticket</h2>
      <p className="muted" style={{ marginTop: 0 }}>
        Paste a rider message as JSON and run it through the live pipeline (AI reading +
        trip-record check). This is the only screen that calls the AI model.
      </p>
      <textarea value={txt} onChange={(e) => setTxt(e.target.value)} />
      <div style={{ margin: '10px 0' }}>
        <button className="btn" onClick={run} disabled={busy}>{busy ? 'Running…' : 'Run triage'}</button>
      </div>
      {err && <div className="err">{err}</div>}
      {out && (
        <>
          <div className="card">
            <h3>Result</h3>
            <div className={'verdict-banner ' + v.tone}>
              <div>
                <div className="vlabel">{v.label}</div>
                <div className="vhint">{v.hint}</div>
              </div>
            </div>
            <div className="kv">
              <span className="k">Urgency</span>
              <span><PriorityBadge p={out.priority} /> <span className="muted">via {out.priority_source === 'risk' ? 'risk signal' : 'policy'}</span></span>
              <span className="k">Sent to</span><span><RouteTag route={out.primary_route} /></span>
              <span className="k">Rider is claiming</span><span>{claimLabel(out.result.claim_type_derived)}</span>
              <span className="k">Data gaps</span><span className="chips"><Chips items={out.result.evidence_flags} empty="none — clean" /></span>
              <span className="k">Risk flags</span><span className="chips"><Chips items={out.result.risk_categories} kind="risk" empty="none" /></span>
              <span className="k">Trust flags</span><span className="chips"><Chips items={out.result.trust_flags} kind="trust" empty="none" /></span>
              <span className="k">Numbers checked</span><span><KeyVals obj={out.result.measured} /></span>
            </div>
          </div>
          <div className="card">
            <h3 style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              For engineers
              <button className="link" onClick={() => setShowRaw((s) => !s)}>{showRaw ? 'Hide' : 'Show'} raw JSON</button>
            </h3>
            {showRaw && <pre className="mono">{JSON.stringify(out, null, 2)}</pre>}
          </div>
        </>
      )}
    </div>
  )
}
