import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, enc } from '../api.js'
import { useFlash } from '../context.jsx'
import { STATUS_LABEL, roomGeometry } from '../format.js'

export const STRATEGY_ORDER = ['graph_coloring', 'sequential', 'round_robin']
export const STRATEGY_LABEL = { cagi: 'CAGI (legacy)', graph_coloring: 'Graph Coloring', sequential: 'Sequential', round_robin: 'Column Round-Robin' }
const SHORT_LABEL = { graph_coloring: 'Graph Coloring', sequential: 'Sequential', round_robin: 'Round-robin' }

export const Icon = {
  sessions: (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"><rect x="3" y="3" width="7" height="9" rx="1.5" /><rect x="14" y="3" width="7" height="5" rx="1.5" /><rect x="14" y="12" width="7" height="9" rx="1.5" /><rect x="3" y="16" width="7" height="5" rx="1.5" /></svg>
  ),
  upload: (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"><path d="M12 15V4m0 0-4 4m4-4 4 4" /><path d="M4 15v4a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-4" /></svg>
  ),
  records: (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"><path d="M4 6h16M4 12h16M4 18h10" /></svg>
  ),
  eligibility: (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"><rect x="4" y="3" width="16" height="18" rx="2" /><path d="m8 12 2.5 2.5L16 9" /></svg>
  ),
  datesheet: (
    <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"><rect x="3.5" y="5" width="17" height="16" rx="2" /><path d="M7.5 3v4m9-4v4M4 10h16m-12 4h3m3 0h2m-8 3.5h3" /></svg>
  ),
  designer: (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"><rect x="3" y="4" width="18" height="3" rx="1" /><rect x="3" y="11" width="7" height="4" rx="1" /><rect x="14" y="11" width="7" height="4" rx="1" /><rect x="3" y="18" width="7" height="2" rx="1" /><rect x="14" y="18" width="7" height="2" rx="1" /></svg>
  ),
  search: (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"><circle cx="11" cy="11" r="6.5" /><path d="m20 20-4.2-4.2" /></svg>
  ),
}

export function Brand({ sub = 'Examination Cell · GLBITM' }) {
  return (
    <>
      <span className="brand-mark" aria-hidden="true" />
      <span><span className="brand-name">ExamEZ</span><span className="brand-sub">{sub}</span></span>
    </>
  )
}

export function Flashes() {
  const { messages, dismiss } = useFlash()
  if (!messages.length) return null
  return (
    <div className="flashes" role="status">
      {messages.map((m) => (
        <div key={m.id} className={`flash ${m.level}`}>
          <span>{m.text}</span>
          <button type="button" className="flash-x" aria-label="Dismiss" onClick={() => dismiss(m.id)}>×</button>
        </div>
      ))}
    </div>
  )
}

export const Badge = ({ status }) => (
  <span className={`badge ${status}`} title={status === 'outdated' ? 'Data changed after this plan was generated — generate again' : undefined}>
    {STATUS_LABEL[status] || status}
  </span>
)

export const Loading = ({ label = 'Loading…' }) => (
  <div className="loading" role="status"><span className="spinner" aria-hidden="true" />{label}</div>
)

export function ErrorPanel({ error, onRetry }) {
  return (
    <section className="panel not-found" role="alert">
      <h2>{error.status === 404 ? 'Not found' : 'Something went wrong'}</h2>
      <p className="muted" style={{ marginBottom: onRetry ? 12 : 0 }}>{error.message}</p>
      {onRetry && <button className="btn" onClick={onRetry}>Try again</button>}
    </section>
  )
}

export function Empty({ title, children, actions }) {
  return (
    <div className="empty">
      {title && <h3>{title}</h3>}
      {children && <p>{children}</p>}
      {actions && <div className="actions" style={{ justifyContent: 'center' }}>{actions}</div>}
    </div>
  )
}

/** Strategy dropdown + Generate button. Navigates to the plan with a flash message. */
export function GenerateForm({ examDate, shift, initial = 'graph_coloring', label = 'Generate', compact = false, fixed = false, primary = true, onDone }) {
  const [strategy, setStrategy] = useState(initial)
  const [busy, setBusy] = useState(false)
  const { flash } = useFlash()
  const navigate = useNavigate()
  const id = `st-${examDate}-${shift}`

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    try {
      const res = await api.post('/api/generate', { exam_date: examDate, shift, strategy })
      flash(res.message, res.level)
      if (onDone) onDone(res)
      else navigate(`/plan/${enc(examDate)}/${enc(shift)}`)
    } catch (err) {
      flash(err.message, 'error')
    } finally {
      setBusy(false)
    }
  }

  if (fixed) {
    return (
      <form onSubmit={submit}>
        <button className={`btn ${primary ? 'primary' : ''}`} type="submit" disabled={busy} style={{ width: '100%' }}>
          {busy ? 'Applying…' : label}
        </button>
      </form>
    )
  }

  return (
    <form className="inline-form" onSubmit={submit}>
      <label className="sr-only" htmlFor={id}>Strategy</label>
      <select id={id} value={strategy} onChange={(e) => setStrategy(e.target.value)} style={compact ? undefined : { minHeight: 38 }}>
        {STRATEGY_ORDER.map((k) => <option key={k} value={k}>{(compact ? SHORT_LABEL : STRATEGY_LABEL)[k]}</option>)}
      </select>
      <button className={`btn primary ${compact ? 'sm' : ''}`} type="submit" disabled={busy}>
        {busy ? 'Generating…' : label}
      </button>
    </form>
  )
}

/** Small room map. `cells` maps "row,col" -> {className, style, title}. Bench layouts get aisle gaps. */
export function MiniMap({ rows, cols, layout = '', cells = {}, size = 'sm', label, highlight }) {
  const w = size === 'big' ? 22 : 16
  const geo = roomGeometry(layout, cols, `${w}px`, `${Math.round(w * 0.6)}px`)
  const items = []
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const key = `${r},${c}`
      const cell = cells[key]
      const me = highlight && highlight[0] === r && highlight[1] === c
      items.push(<i key={key} className={[me ? 'me' : '', cell?.className || ''].join(' ').trim() || undefined}
                    style={{ ...(cell?.style || {}), gridRow: r + 2, gridColumn: geo.gridCol(c) }} title={cell?.title} />)
    }
  }
  return (
    <div className={`mini ${size === 'big' ? 'big paint' : ''}`} role={label ? 'img' : undefined} aria-label={label}
         style={{ gridTemplateColumns: geo.template }}>
      <span className="front" style={{ gridRow: 1 }}>FRONT</span>
      {items}
    </div>
  )
}
