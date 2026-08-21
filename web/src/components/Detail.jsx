import React, { useEffect, useState } from 'react'
import { getTicket } from '../api.js'
import { PriorityBadge, RouteTag, Chips, KeyVals } from '../ui.jsx'
import { VERDICT, claimLabel } from '../labels.js'
import { ACTIONS } from '../decisions.js'

function DecisionBar({ id, decisions, decide, reopen }) {
  const [note, setNote] = useState('')
  const dec = decisions[id]
  if (dec) {
    const act = ACTIONS[dec.action] || { label: dec.action, tone: 'warn' }
    return (
      <div className="card">
        <h3>Decision</h3>
        <div className="decide-bar">
          <span className={'decided ' + act.tone}>✓ {act.label}{dec.note ? ` — ${dec.note}` : ''}</span>
          <span className="muted" style={{ fontSize: 12 }}>{new Date(dec.at).toLocaleString()}</span>
          <button className="link" style={{ marginLeft: 'auto' }} onClick={() => reopen(id)}>Reopen</button>
        </div>
      </div>
    )
  }
  return (
    <div className="card">
      <h3>Your decision — clears it from the open queue</h3>
      <div className="decide-bar" style={{ marginBottom: 10 }}>
        <input className="note-in" placeholder="Optional note (why)…" value={note} onChange={(e) => setNote(e.target.value)} />
      </div>
      <div className="decide-bar">
        {Object.entries(ACTIONS).map(([key, a]) => (
          <button key={key} className={'act ' + a.tone} title={a.hint}
                  onClick={() => decide(id, key, note, new Date().toISOString())}>
            {a.label}
          </button>
        ))}
      </div>
    </div>
  )
}

export default function Detail({ id, decisions, decide, reopen }) {
  const [d, setD] = useState(null)
  const [err, setErr] = useState(null)

  useEffect(() => {
    if (!id) return
    setD(null); setErr(null)
    getTicket(id).then(setD).catch((e) => setErr(e.message))
  }, [id])

  if (!id) return (
    <div className="empty">
      <div className="big">Pick a ticket on the left</div>
      <div>You’ll see what the rider said, what the trip records show, why it was routed this way — then decide.</div>
    </div>
  )
  if (err) return <div className="detail err">{err}</div>
  if (!d) return <div className="empty">Loading…</div>

  const disp = d.disposition
  const res = disp.result
  const claim = disp.extracted_claim || {}
  const a = d.audit
  const m = d.ticket_meta
  const v = VERDICT[res.verdict] || { label: res.verdict, hint: '', tone: 'warn' }

  return (
    <div className="detail">
      <div className="detail-head">
        <PriorityBadge p={disp.priority} />
        <h2>{disp.ticket_id}</h2>
        <span className="muted">suggested team</span>
        <RouteTag route={disp.primary_route} />
        {disp.also_notify.length ? <span className="sub">also notifies {disp.also_notify.join(', ')}</span> : null}
      </div>
      <div className="sub" style={{ marginTop: 4 }}>
        Urgency set by {disp.priority_source === 'risk' ? 'a risk signal' : 'standard policy'}.
      </div>

      <DecisionBar id={id} decisions={decisions} decide={decide} reopen={reopen} />

      <div className="card">
        <h3>What the system suggests</h3>
        <div className={'verdict-banner ' + v.tone}>
          <div>
            <div className="vlabel">{v.label}</div>
            <div className="vhint">{v.hint}</div>
          </div>
        </div>
        <div className="kv">
          <span className="k">Rider is claiming</span>
          <span>{claimLabel(res.claim_type_derived)}
            {claim.claim_type_proposed && claim.claim_type_proposed !== res.claim_type_derived
              ? <span className="muted"> (AI first guessed: {claimLabel(claim.claim_type_proposed)})</span> : null}
          </span>
          <span className="k">Data gaps</span>
          <span className="chips"><Chips items={res.evidence_flags} empty="none — clean" /></span>
          <span className="k">Trust flags</span>
          <span className="chips"><Chips items={res.trust_flags} kind="trust" empty="none" /></span>
          <span className="k">Risk flags</span>
          <span className="chips"><Chips items={res.risk_categories} kind="risk" empty="none" /></span>
          <span className="k">Numbers checked</span>
          <span><KeyVals obj={res.measured} /></span>
        </div>
        {disp.draft_reply && (
          <div style={{ marginTop: 10 }}>
            <span className="k muted">Draft reply to rider</span>
            <pre>{disp.draft_reply}</pre>
          </div>
        )}
      </div>

      <div className="card">
        <h3>What the rider wrote (personal details removed)</h3>
        <div className="kv">
          <span className="k">Channel</span><span>{m.channel}</span>
          <span className="k">Subject</span><span>{m.subject || <span className="muted">—</span>}</span>
          <span className="k">Booking ref</span><span className="mono">{m.booking_ref || <span className="muted">none given</span>}</span>
          <span className="k">Amount claimed</span><span>{m.claimed_amount_inr != null ? '₹' + m.claimed_amount_inr : <span className="muted">—</span>}</span>
        </div>
        <pre>{m.redacted_body}</pre>
      </div>

      <div className="card">
        <h3>Why it was routed this way</h3>
        <p className="muted" style={{ marginTop: 0, fontSize: 13 }}>
          Each step is a fixed rule reading specific trip columns — same input always gives the same result.
        </p>
        <div className="trace">
          {res.trace.map((t, i) => (
            <div className="t" key={i}>
              <span className="rid">{t.rule_id}</span>
              <div className="note">{t.note}</div>
              <div style={{ margin: '4px 0' }}><KeyVals obj={t.values_seen} /></div>
              <div className="reads">from columns: {t.columns_read.join(', ')}</div>
            </div>
          ))}
        </div>
      </div>

      {a && (
        <div className="card">
          <h3>AI extraction record</h3>
          <div className="kv">
            <span className="k">Model</span><span>{a.model} · {a.prompt_version}</span>
            <span className="k">Input fingerprint</span><span className="mono">{a.input_hash.slice(0, 16)}…</span>
            <span className="k">Personal data removed</span><span>{a.pii_detected ? 'yes' : 'no'}</span>
            <span className="k">Forced risk flags</span><span className="chips"><Chips items={a.floor_categories} kind="risk" empty="none" /></span>
            <span className="k">AI reasoning</span><span>{claim.risk ? claim.risk.rationale : ''}</span>
            {a.error && (<><span className="k err">Error</span><span className="err">{a.error} (failed safe — routed to a human)</span></>)}
          </div>
        </div>
      )}
    </div>
  )
}
