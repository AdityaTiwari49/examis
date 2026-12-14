import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, enc } from '../api.js'
import { Badge, Empty, ErrorPanel, Loading, STRATEGY_LABEL } from '../components/ui.jsx'
import RulesPanel from '../components/Rules.jsx'
import { useApi, useFlash } from '../context.jsx'
import { ms, pct, thousands, weekday } from '../format.js'

export default function Dashboard() {
  const { data, error, loading, reload } = useApi('/api/dashboard')
  const { flash } = useFlash()
  const navigate = useNavigate()
  const [loadingSample, setLoadingSample] = useState(false)

  const loadSample = async () => {
    setLoadingSample(true)
    try {
      const res = await api.post('/api/sample-data')
      flash(res.message, 'success')
      reload()
    } catch (err) {
      flash(err.message, 'error')
    } finally {
      setLoadingSample(false)
    }
  }

  return (
    <>
      <div className="page-head dashboard-head">
        <div>
          <h1>Examination sessions</h1>
          <p>Each date and shift becomes one seating plan. Generate with the Graph Coloring strategy, or a baseline to compare.</p>
        </div>
        <div className="actions">
          <Link className="btn" to="/upload">Upload data</Link>
          <Link className="btn" to="/lookup">Open seat lookup</Link>
        </div>
      </div>

      {loading && !data && <Loading />}
      {error && <ErrorPanel error={error} onRetry={reload} />}
      {data && (
        <div className="stack">
          <section className="kpis" aria-label="Summary">
            <div className="kpi"><div className="v">{thousands(data.kpis.students)}</div><div className="l">Registered students</div></div>
            <div className="kpi"><div className="v">{data.kpis.rooms}</div><div className="l">Examination rooms</div></div>
            <div className="kpi"><div className="v">{thousands(data.kpis.capacity)}</div><div className="l">Total seating capacity</div></div>
            <div className="kpi"><div className="v">{data.kpis.papers}</div><div className="l">Scheduled papers</div>
              <div className="h">across {data.kpis.sessions} session{data.kpis.sessions === 1 ? '' : 's'}</div></div>
          </section>

          <section className="panel">
            <div className="panel-head"><div><h2>Sessions</h2><p>Grouped by examination date and shift.</p></div></div>
            {data.sessions.length ? (
              <div className="table-wrap">
                <table className="data sessions-table">
                  <thead><tr>
                    <th>Date</th><th>Shift</th><th className="r">Papers</th><th className="r">Candidates</th>
                    <th>Status</th><th>Last plan</th><th>Generate</th><th>View</th>
                  </tr></thead>
                  <tbody>
                    {data.sessions.map((s) => (
                      <tr key={`${s.exam_date}-${s.shift}`}>
                        <td className="date-cell"><strong>{s.exam_date}</strong><span>{weekday(s.exam_date)}</span></td>
                        <td>{s.shift}</td>
                        <td className="r num">{s.papers}</td>
                        <td className="r num">{thousands(s.candidates)}
                          {s.debarred > 0 && <><br /><small className="bad" title="Below the attendance cut-off">{s.debarred} not eligible</small></>}</td>
                        <td><Badge status={s.status} /></td>
                        <td>
                          {s.run ? (
                            <>
                              <span className="num">{thousands(s.allocated)} seated · {s.rooms_used} rooms</span><br />
                              <small>{STRATEGY_LABEL[s.run.strategy]} · <span className={s.run.conflicts === 0 ? 'zero' : 'bad'}>{s.run.conflicts} conflicts</span></small>
                            </>
                          ) : <small>—</small>}
                        </td>
                        <td><Link className="btn sm primary" to={`/generate/${enc(s.exam_date)}/${enc(s.shift)}`}>
                          {s.status === 'partial' ? 'Seat remaining papers' : s.allocated ? 'Regenerate' : 'Generate'}</Link></td>
                        <td>
                          <div className="actions">
                            <Link className="btn sm" to={`/plan/${enc(s.exam_date)}/${enc(s.shift)}`}>Plan &amp; downloads</Link>
                            <Link className="btn sm" to={`/compare/${enc(s.exam_date)}/${enc(s.shift)}`}>Compare</Link>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <Empty title="No examination schedule yet"
                     actions={<>
                       <button className="btn primary" onClick={() => navigate('/upload')}>Go to upload</button>
                       <button className="btn dashboard-secondary" onClick={loadSample} disabled={loadingSample}>
                         {loadingSample ? 'Loading…' : 'Load sample data'}</button>
                     </>}>
                Upload students, the schedule and rooms — or load the sample dataset to try ExamEZ straight away.
              </Empty>
            )}
          </section>

          <RulesPanel settings={data.settings} onSaved={reload} />

          <section className="panel">
            <div className="panel-head"><div><h2>Recent allocation runs</h2><p>Every generation is logged with its quality metrics.</p></div></div>
            {data.runs.length ? (
              <div className="table-wrap">
                <table className="data">
                  <thead><tr><th>When</th><th>Session</th><th>Strategy</th><th className="r">Seated</th><th className="r">Rooms</th>
                    <th className="r">Utilisation</th><th className="r">Conflicts</th><th className="r">Diagonal</th><th>Rules</th><th className="r">Time</th></tr></thead>
                  <tbody>
                    {data.runs.map((r) => (
                      <tr key={r.id}>
                        <td><small className="num">{r.created_at}</small></td>
                        <td><Link to={`/plan/${enc(r.exam_date)}/${enc(r.shift)}`}>{r.exam_date} {r.shift}</Link></td>
                        <td>{STRATEGY_LABEL[r.strategy] || r.strategy}</td>
                        <td className="r num">{thousands(r.allocated)} / {thousands(r.candidates)}</td>
                        <td className="r num">{r.rooms_used}</td>
                        <td className="r num">{pct(r.utilisation)}</td>
                        <td className="r num"><span className={r.conflicts === 0 ? 'zero' : 'bad'}>{thousands(r.conflicts)}</span></td>
                        <td className="r num">{thousands(r.diagonal_conflicts)}</td>
                        <td><small>{r.diagonal ? '8 neighbours' : '4 neighbours'}{r.cutoff != null ? ` · ≥${r.cutoff}%` : ''}{r.excluded ? ` · ${r.excluded} left out` : ''}</small></td>
                        <td className="r num">{ms(r.runtime_ms)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : <Empty>No plans generated yet. Choose a strategy on a session above and press Generate.</Empty>}
          </section>
        </div>
      )}
    </>
  )
}
