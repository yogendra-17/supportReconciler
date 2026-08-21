import React from 'react'
import { PriorityBadge, RouteTag, Chips } from '../ui.jsx'
import { claimLabel, routeLabel } from '../labels.js'
import { ACTIONS } from '../decisions.js'

export default function Queue({ data, selected, onSelect, filters, setFilters, view, setView, decisions, openCount, resolvedCount }) {
  let rows = data ? data.tickets : []
  rows = rows.filter((r) => (view === 'resolved' ? decisions[r.ticket_id] : !decisions[r.ticket_id]))
  if (filters.priority) rows = rows.filter((r) => r.priority === filters.priority)
  if (filters.route) rows = rows.filter((r) => r.primary_route === filters.route)
  const routes = data ? Object.keys(data.by_route).sort() : []
  const active = filters.priority || filters.route

  return (
    <div className="queue">
      <div className="filters">
        <div className="seg">
          <button className={view === 'open' ? 'on' : ''} onClick={() => setView('open')}>Open ({openCount})</button>
          <button className={view === 'resolved' ? 'on' : ''} onClick={() => setView('resolved')}>Resolved ({resolvedCount})</button>
        </div>
      </div>
      <div className="filters" style={{ borderTop: 'none' }}>
        <select value={filters.priority} onChange={(e) => setFilters({ ...filters, priority: e.target.value })}>
          <option value="">Any urgency</option>
          <option value="P1">P1 · Urgent</option>
          <option value="P2">P2 · Soon</option>
          <option value="P3">P3 · Routine</option>
        </select>
        <select value={filters.route} onChange={(e) => setFilters({ ...filters, route: e.target.value })}>
          <option value="">Any team</option>
          {routes.map((r) => <option key={r} value={r}>{routeLabel(r)} ({data.by_route[r]})</option>)}
        </select>
        {active
          ? <button className="link" onClick={() => setFilters({ priority: '', route: '' })}>Clear</button>
          : null}
        <span className="count">{rows.length} shown</span>
      </div>
      {rows.length === 0 && (
        <div className="empty" style={{ height: 140 }}>
          {view === 'resolved' ? 'Nothing resolved yet.' : 'Inbox zero — no open tickets match.'}
        </div>
      )}
      {rows.map((r) => {
        const dec = decisions[r.ticket_id]
        const act = dec ? ACTIONS[dec.action] : null
        return (
          <div key={r.ticket_id}
               className={'row' + (r.ticket_id === selected ? ' sel' : '') + (dec ? ' done' : '')}
               onClick={() => onSelect(r.ticket_id)}>
            <div className="top">
              <PriorityBadge p={r.priority} />
              <span className="id">{r.ticket_id}</span>
              {act && <span className={'tick ' + act.tone}>✓ {act.label}</span>}
            </div>
            <div className="sum">{r.summary || <em className="muted">no summary</em>}</div>
            <div className="meta">
              <span className="chip" title="What the rider is claiming">{claimLabel(r.claim_type)}</span>
              <RouteTag route={r.primary_route} />
              <Chips items={r.risk_categories} kind="risk" />
              <Chips items={r.trust_flags} kind="trust" />
            </div>
          </div>
        )
      })}
    </div>
  )
}
