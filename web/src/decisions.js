// Agent decisions, kept in the browser (localStorage). The API is a read-only
// browse layer, so "resolving" a ticket is a local workflow state, not a server
// write. Each decision records the action, an optional note, and a timestamp so
// the console can show who did what — and drop it out of the open queue.

import { useCallback, useSyncExternalStore } from 'react'

const KEY = 'cityflo.decisions.v1'

// The three moves an agent can make on a suggested ticket.
export const ACTIONS = {
  resolve: { label: 'Resolve', hint: 'Accept the suggestion and close it.', tone: 'ok' },
  escalate: { label: 'Escalate', hint: 'Send to a human / specialist team.', tone: 'warn' },
  dismiss: { label: 'Dismiss', hint: 'Not actionable — close with no action.', tone: 'bad' },
}

function read() {
  try { return JSON.parse(localStorage.getItem(KEY)) || {} }
  catch { return {} }
}

// External store so every component re-renders when a decision is made.
const listeners = new Set()
let cache = read()

function emit() {
  cache = read()
  listeners.forEach((l) => l())
}

function subscribe(l) { listeners.add(l); return () => listeners.delete(l) }
function snapshot() { return cache }

export function useDecisions() {
  const all = useSyncExternalStore(subscribe, snapshot)

  const decide = useCallback((ticketId, action, note, at) => {
    const next = { ...read(), [ticketId]: { action, note: note || '', at } }
    localStorage.setItem(KEY, JSON.stringify(next))
    emit()
  }, [])

  const reopen = useCallback((ticketId) => {
    const next = { ...read() }
    delete next[ticketId]
    localStorage.setItem(KEY, JSON.stringify(next))
    emit()
  }, [])

  return { decisions: all, decide, reopen }
}
