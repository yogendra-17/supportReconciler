import React, { useEffect, useState } from 'react'
import { getQueue } from './api.js'
import { useDecisions } from './decisions.js'
import Queue from './components/Queue.jsx'
import Detail from './components/Detail.jsx'
import Triage from './components/Triage.jsx'
import Legend from './components/Legend.jsx'

export default function App() {
  const [q, setQ] = useState(null)
  const [selected, setSelected] = useState(null)
  const [filters, setFilters] = useState({ priority: '', route: '' })
  const [view, setView] = useState('open') // open | resolved
  const [tab, setTab] = useState('queue')
  const [showHelp, setShowHelp] = useState(false)
  const [err, setErr] = useState(null)
  const { decisions, decide, reopen } = useDecisions()

  useEffect(() => { getQueue().then(setQ).catch((e) => setErr(e.message)) }, [])

  const total = q ? q.count : 0
  const resolvedCount = q ? q.tickets.filter((t) => decisions[t.ticket_id]).length : 0
  const openCount = total - resolvedCount

  return (
    <>
      <header>
        <h1>Cityflo support triage</h1>
        {q && (
          <span className="stats">
            <span className="stat"><b>{openCount}</b> open</span>
            <span className="stat"><b>{resolvedCount}</b> resolved</span>
            <span className="stat" title="Urgent — handle now">P1 <b>{q.by_priority.P1 || 0}</b></span>
            <span className="stat" title="Needs attention today">P2 <b>{q.by_priority.P2 || 0}</b></span>
            <span className="stat" title="Routine queue">P3 <b>{q.by_priority.P3 || 0}</b></span>
          </span>
        )}
        {err && <span className="err">Can’t reach API: {err}</span>}
        <div className="tabs">
          <button className="help-toggle" title="What do these words mean?" onClick={() => setShowHelp((s) => !s)}>?</button>
          <button className={'btn' + (tab === 'queue' ? '' : ' ghost')} onClick={() => setTab('queue')}>Queue</button>
          <button className={'btn' + (tab === 'triage' ? '' : ' ghost')} onClick={() => setTab('triage')}>Triage new</button>
        </div>
      </header>
      {tab === 'queue' ? (
        <div className="layout">
          <Queue data={q} selected={selected} onSelect={setSelected} filters={filters} setFilters={setFilters}
                 view={view} setView={setView} decisions={decisions} openCount={openCount} resolvedCount={resolvedCount} />
          {showHelp
            ? <div className="detail"><Legend /></div>
            : <Detail id={selected} decisions={decisions} decide={decide} reopen={reopen} />}
        </div>
      ) : (
        <Triage />
      )}
    </>
  )
}
