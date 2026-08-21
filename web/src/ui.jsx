// Small shared presentational helpers.
import React from 'react'
import { PRIORITY, routeLabel, routeHint, flagHint } from './labels.js'

export function PriorityBadge({ p }) {
  const info = PRIORITY[p]
  return (
    <span className={'badge ' + (p || '').toLowerCase()} title={info ? info.hint : p}>
      {info ? info.label : p}
    </span>
  )
}

export function RouteTag({ route }) {
  return <span className="chip route" title={routeHint(route)}>{routeLabel(route)}</span>
}

// Renders a flat object as readable "key: value" pairs instead of raw JSON.
// Values that are themselves arrays/objects are shown compactly but still without
// braces-and-quotes noise. Empty → a muted dash.
export function KeyVals({ obj }) {
  const keys = obj ? Object.keys(obj) : []
  if (keys.length === 0) return <span className="muted">—</span>
  const fmt = (v) => {
    if (v == null) return '—'
    if (Array.isArray(v)) return v.length ? v.join(', ') : '—'
    if (typeof v === 'object') return Object.entries(v).map(([k, x]) => `${k.replace(/_/g, ' ')} ${x}`).join(', ')
    return String(v)
  }
  return (
    <span className="kvinline">
      {keys.map((k) => (
        <span className="kvpair" key={k}>
          <span className="kvk">{k.replace(/_/g, ' ')}</span>
          <span className="kvv">{fmt(obj[k])}</span>
        </span>
      ))}
    </span>
  )
}

// Renders chips for a list. Each chip shows its plain-language hint on hover.
// When empty: renders nothing by default, or a muted placeholder if `empty` is given.
export function Chips({ items, kind, empty }) {
  if (!items || items.length === 0) {
    return empty ? <span className="muted">{empty}</span> : null
  }
  return items.map((x, i) => (
    <span key={i} className={'chip ' + (kind || '')} title={flagHint(x)}>{x.replace(/_/g, ' ')}</span>
  ))
}
