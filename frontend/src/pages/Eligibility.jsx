import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, enc } from '../api.js'
import { Empty, ErrorPanel, Loading } from '../components/ui.jsx'
import { useApi, useFlash } from '../context.jsx'
import { thousands, yearLabel } from '../format.js'

const STATUSES = [['debarred', 'Detained'], ['eligible', 'Eligible'], ['missing', 'No attendance uploaded'], ['all', 'All students']]

export default function Eligibility() {
  const [params, setParams] = useSearchParams()
  const status = params.get('status') || 'debarred'
  const { data, error, loading, reload } = useApi(`/api/eligibility?${params.toString() || 'status=debarred'}`)
  const { flash } = useFlash()
  const [q, setQ] = useState(params.get('q') || '')
  const [cutoff, setCutoff] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => setQ(params.get('q') || ''), [params])
  useEffect(() => {
    if (data) setCutoff(String(data.settings.attendance_cutoff))
  }, [data?.settings.attendance_cutoff])

  async function update(url, payload, message) {
    setBusy(true)
    try {
      await api.post(url, payload)
      flash(message, 'success')
      reload()
    } catch (problem) {
      flash(problem.message, 'error')
    } finally {
      setBusy(false)
    }
  }

  const setParam = (k, v) => {
    const n = new URLSearchParams(params)
    if (v) n.set(k, v); else n.delete(k)
    if (k !== 'page') n.delete('page')
    setParams(n)
  }

  if (loading && !data) return <Loading />
  if (error) return <ErrorPanel error={error} onRetry={reload} />
  const s = data.settings
  const cut = s.attendance_cutoff
  const exportStatus = status === 'eligible' ? 'eligible' : 'debarred'
  const exportLabel = exportStatus === 'eligible' ? 'Eligible students list' : 'Detained students list'
  const exportFilters = new URLSearchParams(params)
  exportFilters.delete('status')
  exportFilters.delete('page')
  const exportUrl = (format) => `/api/eligibility/${exportStatus}.${format}?${exportFilters}`

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Attendance eligibility</h1>
          <p>{s.attendance_rule
            ? <>Students below <strong>{cut}%</strong> need a manual allowance to sit the exam.</>
            : 'Attendance enforcement is off. All students can be seated.'}</p>
        </div>
        <div className="actions">
          <Link className="btn" to="/upload">Upload attendance</Link>
        </div>
      </div>

      <div className="stack">
        <section className="panel" aria-label="Attendance settings">
          <form className="filters" onSubmit={(event) => {
            event.preventDefault()
            update('/api/settings', { attendance_cutoff: Number(cutoff) }, 'Attendance cut-off saved. Regenerate affected seating plans.')
          }}>
            <div className="field">
              <label htmlFor="eligibility-cutoff">Minimum attendance (%)</label>
              <input id="eligibility-cutoff" type="number" min="0" max="100" step="any" required
                value={cutoff} onChange={(event) => setCutoff(event.target.value)} />
            </div>
            <button className="btn primary" type="submit" disabled={busy || loading || !cutoff || Number(cutoff) === cut}>
              Save cut-off
            </button>
          </form>
        </section>
        <section className="kpis" aria-label="Eligibility summary">
          <div className="kpi"><div className="v">{thousands(data.totals.total)}</div><div className="l">Registered students</div></div>
          <div className="kpi"><div className="v zero">{thousands(data.totals.eligible)}</div><div className="l">Eligible by attendance or allowance</div></div>
          <div className="kpi"><div className="v bad">{thousands(data.totals.debarred)}</div><div className="l">Detained by attendance criteria</div></div>
          <div className="kpi"><div className="v">{thousands(data.totals.missing)}</div><div className="l">No attendance uploaded</div>
            <div className="h">treated as eligible</div></div>
        </section>

        <details className="panel">
          <summary className="panel-body">Class summary</summary>
          {data.classes.length ? (
            <div className="table-wrap">
              <table className="data">
                <thead><tr><th>Branch</th><th>Year</th><th className="r">Semester</th><th className="r">Students</th>
                  <th className="r">Eligible</th><th className="r">Detained</th><th className="r">No data</th><th className="r">Average</th><th>Share eligible for seating</th></tr></thead>
                <tbody>
                  {data.classes.map((c) => {
                    const share = c.total ? c.eligible_for_seating / c.total : 0
                    return (
                      <tr key={`${c.branch}-${c.semester}`} className="clickable"
                          onClick={() => setParams({ status: 'debarred', branch: c.branch, semester: c.semester })}>
                        <td><strong>{c.branch}</strong></td><td>{yearLabel(c.semester)}</td><td className="r num">{c.semester}</td>
                        <td className="r num">{c.total}</td><td className="r num">{c.eligible}</td>
                        <td className={`r num ${c.debarred ? 'bad' : ''}`}>{c.debarred}</td><td className="r num">{c.missing}</td>
                        <td className="r num">{c.average == null ? '—' : `${c.average}%`}</td>
                        <td><div className="bar share" aria-label={`${Math.round(share * 100)}% eligible`}><i style={{ width: `${share * 100}%` }} /></div></td>
                      </tr>)
                  })}
                </tbody>
              </table>
            </div>
          ) : <Empty title="No students yet" actions={<Link className="btn primary" to="/upload">Go to upload</Link>}>Upload students with an attendance column, or an attendance sheet.</Empty>}
        </details>

        <section className="panel">
          <nav className="tabs inner" aria-label="Student status">
            {STATUSES.map(([k, label]) => (
              <button key={k} type="button" aria-current={status === k ? 'page' : undefined} onClick={() => setParam('status', k)}>{label}</button>
            ))}
          </nav>
          {['eligible', 'debarred'].includes(status) && <div className="filters">
            <a className="btn" href={exportUrl('csv')}>{exportLabel} (CSV)</a>
            <a className="btn primary" href={exportUrl('pdf')}>{exportLabel} (PDF)</a>
            <a className="btn" href={exportUrl('xlsx')}>{exportLabel} (Excel)</a>
          </div>}
          <form className="filters" onSubmit={(e) => { e.preventDefault(); setParam('q', q.trim()) }}>
            <div className="field grow"><label htmlFor="eq">Search</label>
              <input id="eq" type="search" value={q} placeholder="Roll number or name" onChange={(e) => setQ(e.target.value)} /></div>
            {(params.get('branch') || params.get('semester')) && (
              <div className="field"><label>Class</label>
                <button type="button" className="btn" onClick={() => { const n = new URLSearchParams(params); n.delete('branch'); n.delete('semester'); setParams(n) }}>
                  {params.get('branch')} sem {params.get('semester')} ×</button></div>
            )}
            <button className="btn primary" type="submit">Search</button>
          </form>
          {data.items.length ? (
            <>
              <div className="table-wrap">
                <table className="data">
                  <thead><tr><th>Roll number</th><th>Name</th><th>Branch</th><th>Year</th><th>Section</th><th className="r">Attendance</th><th>Status</th><th /></tr></thead>
                  <tbody>{data.items.map((r) => {
                    const below = r.attendance != null && r.attendance < cut
                    return (
                      <tr key={r.roll_no}>
                        <td className="roll">{r.roll_no}</td><td>{r.name}</td><td>{r.branch}</td><td>{yearLabel(r.semester)}</td>
                        <td>{r.section || '—'}</td>
                        <td className={`r num ${below ? 'bad' : ''}`}>{r.attendance == null ? '—' : `${r.attendance}%`}</td>
                        <td>{r.attendance_override ? <span className="badge allocated">Manually allowed</span>
                          : r.attendance == null ? <span className="badge pending">No data</span>
                          : below ? <span className="badge debarred">Not eligible</span> : <span className="badge allocated">Eligible</span>}</td>
                        <td className="r"><div className="actions">
                          {(below || r.attendance_override) && <button type="button" className="btn sm" disabled={busy || loading}
                            aria-label={`${r.attendance_override ? 'Remove allowance for' : 'Allow'} ${r.name} (${r.roll_no})`}
                            onClick={() => update(`/api/eligibility/${enc(r.roll_no)}/allowance`,
                              { allowed: !r.attendance_override }, r.attendance_override
                                ? 'Allowance removed. Regenerate affected seating plans.'
                                : 'Student allowed to sit exams. Regenerate affected seating plans.')}>
                            {r.attendance_override ? 'Remove allowance' : 'Allow exam'}
                          </button>}
                          <Link to={`/lookup?roll_no=${enc(r.roll_no)}`}>Seats</Link>
                        </div></td>
                      </tr>)
                  })}</tbody>
                </table>
              </div>
              <div className="pager">
                <span>{(data.page - 1) * data.per_page + 1}–{(data.page - 1) * data.per_page + data.items.length} of {thousands(data.total)} students</span>
                {data.pages > 1 && (
                  <div className="actions">
                    {data.page > 1 && <button className="btn sm" onClick={() => setParam('page', data.page - 1)}>Previous</button>}
                    <span style={{ alignSelf: 'center' }}>Page {data.page} of {data.pages}</span>
                    {data.page < data.pages && <button className="btn sm" onClick={() => setParam('page', data.page + 1)}>Next</button>}
                  </div>
                )}
              </div>
            </>
          ) : <Empty>{status === 'debarred' ? 'No detained students match.' : 'No students match.'}</Empty>}
        </section>
      </div>
    </>
  )
}
