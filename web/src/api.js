// API client. In dev, BASE is "" and Vite proxies /api to the FastAPI service.
// In prod, set VITE_API_BASE to the API origin at build time.
const BASE = import.meta.env.VITE_API_BASE || ''

async function req(path, opts) {
  const r = await fetch(BASE + path, opts)
  const body = await r.json().catch(() => ({ detail: r.statusText }))
  if (!r.ok) throw new Error(body.detail || `HTTP ${r.status}`)
  return body
}

export const getQueue = () => req('/api/queue')
export const getTicket = (id) => req('/api/ticket/' + encodeURIComponent(id))
export const triage = (ticket) =>
  req('/api/triage', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(ticket),
  })
