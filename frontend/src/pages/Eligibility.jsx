import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { enc } from '../api.js'
import { Empty, ErrorPanel, Loading } from '../components/ui.jsx'
import { useApi } from '../context.jsx'
import { thousands, yearLabel } from '../format.js'

const STATUSES = [['debarred', 'Below cut-off'], ['eligible', 'Eligible'], ['missing', 'No attendance uploaded'], ['all', 'All students']]

export default function Eligibility() {
  const [params, setParams] = useSearchParams()
  const status = params.get('status') || 'debarred'
  const { data, error, loading, reload } = useApi(`/api/eligibility?${params.toString() || 'status=debarred'}`)
  const [q, setQ] = useState(params.get('q') || '')
  useEffect(() => setQ(params.get('q') || ''), [params])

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

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Attendance eligibility</h1>
          <p>Students need at least <strong>{cut}%</strong> overall attendance to sit the examination.
            {s.attendance_rule ? ' Students below it are left out of every seating plan.' : ' The rule is switched off, so everyone is seated.'}{' '}
            Change the cut-off under Exam rules on the <Link to="/">Sessions</Link> page.</p>
        </div>
        <div className="actions">
          <Link className="btn" to="/upload">Upload attendance</Link>
          <a className="btn" href="/api/eligibility/debarred.csv">Detained students list (CSV)</a>
          <a className="btn primary" href="/api/eligibility/debarred.pdf">Detained students list (PDF)</a>
        </div>
      </div>

      <div className="stack">
        <section className="kpis" aria-label="Eligibility summary">
          <div className="kpi"><div className="v">{thousands(data.totals.total)}</div><div className="l">Registered students</div></div>
          <div className="kpi"><div className="v zero">{thousands(data.totals.eligible)}</div><div className="l">Eligible ({cut}% or more)</div></div>
          <div className="kpi"><div className="v bad">{thousands(data.totals.debarred)}</div><div className="l">Below {cut}%</div></div>
          <div className="kpi"><div className="v">{thousands(data.totals.missing)}</div><div className="l">No attendance uploaded</div>
            <div className="h">treated as eligible</div></div>
        </section>

        <section className="panel">
          <div className="panel-head"><div><h2>By class</h2><p>Click a row to list its students below the cut-off.</p></div></div>
          {data.classes.length ? (
            <div className="table-wrap">
              <table className="data">
                <thead><tr><th>Branch</th><th>Year</th><th className="r">Semester</th><th className="r">Students</th>
                  <th className="r">Eligible</th><th className="r">Below cut-off</th><th className="r">No data</th><th className="r">Average</th><th>Share eligible</th></tr></thead>
                <tbody>
                  {data.classes.map((c) => {
                    const share = c.total ? (c.eligible + c.missing) / c.total : 0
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
        </section>

        <section className="panel">
          <nav className="tabs inner" aria-label="Student status">
            {STATUSES.map(([k, label]) => (
              <button key={k} type="button" aria-current={status === k ? 'page' : undefined} onClick={() => setParam('status', k)}>{label}</button>
            ))}
          </nav>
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
                        <td>{r.attendance == null ? <span className="badge pending">No data</span>
                          : below ? <span className="badge debarred">Not eligible</span> : <span className="badge allocated">Eligible</span>}</td>
                        <td className="r"><Link to={`/lookup?roll_no=${enc(r.roll_no)}`}>Seats</Link></td>
                      </tr>)
                  })}</tbody>
                </table>
              </div>
              <div className="pager">
                <span>{thousands(data.total)} student{data.total === 1 ? '' : 's'}</span>
                {data.pages > 1 && (
                  <div className="actions">
                    {data.page > 1 && <button className="btn sm" onClick={() => setParam('page', data.page - 1)}>Previous</button>}
                    <span style={{ alignSelf: 'center' }}>Page {data.page} of {data.pages}</span>
                    {data.page < data.pages && <button className="btn sm" onClick={() => setParam('page', data.page + 1)}>Next</button>}
                  </div>
                )}
              </div>
            </>
          ) : <Empty>{status === 'debarred' ? `No student is below ${cut}%.` : 'No students match.'}</Empty>}
        </section>
      </div>
    </>
  )
}
