import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { enc } from '../api.js'
import { ErrorPanel, GenerateForm, Loading, MiniMap, STRATEGY_LABEL } from '../components/ui.jsx'
import { useApi } from '../context.jsx'
import { ms, pct, roomGeometry, thousands } from '../format.js'

export function previewCells(grid, colors, room = null, diagonal = false) {
  const at = new Map(grid.map((s) => [`${s.row},${s.col}`, s]))
  const geo = room ? roomGeometry(room.layout, room.cols, '1px') : null
  const lateral = (c1, c2) => !geo || !geo.benches || room.aisle_adjacent || geo.benchOf(c1) === geo.benchOf(c2)
  const cells = {}
  grid.forEach((s) => {
    const dirs = diagonal ? [[0, -1], [0, 1], [-1, 0], [1, 0], [-1, -1], [-1, 1], [1, -1], [1, 1]] : [[0, -1], [0, 1], [-1, 0], [1, 0]]
    const same = dirs.some(([dr, dc]) =>
      (dc === 0 || lateral(s.col, s.col + dc)) && at.get(`${s.row + dr},${s.col + dc}`)?.subject_code === s.subject_code)
    const col = colors[s.subject_code]
    cells[`${s.row},${s.col}`] = {
      className: same ? 'cf' : '',
      style: { background: col.bg, boxShadow: `inset 3px 0 0 ${col.ink}` },
      title: `${s.label} ${s.roll_no} ${s.subject_code}`,
    }
  })
  return cells
}

export default function Compare() {
  const { date, shift } = useParams()
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const room = params.get('room')
  const { data, error, loading, reload } = useApi(`/api/compare/${enc(date)}/${enc(shift)}${room ? `?room=${enc(room)}` : ''}`)

  if (loading && !data) return <Loading label="Running all three strategies…" />
  if (error) return <ErrorPanel error={error} onRetry={reload} />

  const graph_coloring = data.metrics.graph_coloring
  const worst = Math.max(...data.order.map((s) => data.metrics[s].total_conflicts), 1)
  const pv = data.preview

  return (
    <>
      <div className="page-head">
        <div>
          <div className="crumbs"><Link to="/">Sessions</Link> / <Link to={`/plan/${enc(date)}/${enc(shift)}`}>{date} {shift}</Link> / Compare</div>
          <h1>Strategy comparison</h1>
          <p>All three strategies run on the same {thousands(graph_coloring.candidates_count)} candidates ({Object.keys(data.papers).length} papers) and
            the same rooms. Nothing is saved until you apply one.</p>
          <p className="muted">Rules: {data.settings.diagonal_rule ? 'side, front–back and diagonal neighbours' : 'side and front–back neighbours'}
            {data.settings.attendance_rule ? ` · attendance ≥ ${data.settings.attendance_cutoff}% (${data.debarred} student${data.debarred === 1 ? '' : 's'} left out)` : ' · attendance rule off'}.</p>
        </div>
      </div>

      <div className="stack">
        <div className="compare-grid">
          {data.order.map((key) => {
            const m = data.metrics[key]
            const best = key === 'graph_coloring'
            return (
              <section key={key} className={`panel strat ${best ? 'best' : ''}`}>
                <h3>{STRATEGY_LABEL[key]} {best && <span className="badge allocated">Proposed</span>}</h3>
                <div>
                  <div className={`big ${m.total_conflicts === 0 ? 'zero' : 'bad'}`}>{thousands(m.total_conflicts)}</div>
                  <small>same-paper neighbour pairs ({thousands(m.lateral_conflicts)} side by side, {thousands(m.diagonal_conflicts)} diagonal)</small>
                </div>
                <div className="bar" aria-hidden="true"><i style={{ width: `${(m.total_conflicts / worst) * 100}%` }} /></div>
                <div className="facts">
                  <div><span>Seated</span><strong className={`num ${m.unallocated_count ? 'bad' : ''}`}>{thousands(m.allocated_count)} / {thousands(m.candidates_count)}</strong></div>
                  <div><span>Rooms used</span><strong>{m.rooms_used}</strong></div>
                  <div><span>Utilisation</span><strong className="num">{pct(m.utilisation_pct)}</strong></div>
                  <div><span>Engine time (median of 5)</span><strong className="num">{ms(m.runtime_ms)}</strong></div>
                </div>
                <ApplyButton date={date} shift={shift} strategy={key} primary={best} />
              </section>
            )
          })}
        </div>

        <section className="panel">
          <div className="panel-head"><div><h2>Metrics side by side</h2></div></div>
          <div className="table-wrap">
            <table className="data">
              <thead><tr><th>Strategy</th><th className="r">Candidates</th><th className="r">Allocated</th><th className="r">Unallocated</th><th className="r">Rooms used</th>
                <th className="r">Utilisation</th><th className="r">Conflicts</th><th className="r">Side by side</th><th className="r">Diagonal</th><th className="r">Time</th></tr></thead>
              <tbody>
                {data.order.map((key) => {
                  const m = data.metrics[key]
                  return (
                    <tr key={key} style={key === 'graph_coloring' ? { background: 'var(--green-wash)' } : undefined}>
                      <td><strong>{STRATEGY_LABEL[key]}</strong></td>
                      <td className="r num">{thousands(m.candidates_count)}</td><td className="r num">{thousands(m.allocated_count)}</td>
                      <td className={`r num ${m.unallocated_count ? 'bad' : ''}`}>{m.unallocated_count}</td>
                      <td className="r num">{m.rooms_used}</td><td className="r num">{pct(m.utilisation_pct)}</td>
                      <td className={`r num ${m.total_conflicts === 0 ? 'zero' : 'bad'}`}>{thousands(m.total_conflicts)}</td>
                      <td className="r num">{thousands(m.lateral_conflicts)}</td><td className="r num">{thousands(m.diagonal_conflicts)}</td><td className="r num">{ms(m.runtime_ms)}</td>
                    </tr>)
                })}
              </tbody>
            </table>
          </div>
        </section>

        {pv && (
          <section className="panel">
            <div className="panel-head">
              <div><h2>Room {pv.room.room_no} under each strategy</h2>
                <p>Same room, same session. Seats outlined in red share a paper with a neighbour.</p></div>
              <div className="inline-form">
                <label className="sr-only" htmlFor="room">Room</label>
                <select id="room" value={pv.room.room_no} onChange={(e) => navigate(`?room=${enc(e.target.value)}`)}>
                  {data.room_order.map((r) => <option key={r}>{r}</option>)}
                </select>
              </div>
            </div>
            <div className="panel-body mini-compare">
              {data.order.map((key) => (
                <div key={key}>
                  <h3>{STRATEGY_LABEL[key]}</h3>
                  <MiniMap rows={pv.room.rows} cols={pv.room.cols} layout={pv.room.layout} size="big"
                           cells={previewCells(pv.grids[key], data.colors, pv.room, data.settings.diagonal_rule)}
                           label={`Room ${pv.room.room_no} under ${STRATEGY_LABEL[key]}`} />
                </div>
              ))}
            </div>
          </section>
        )}
      </div>
    </>
  )
}

function ApplyButton({ date, shift, strategy, primary }) {
  return <GenerateForm examDate={date} shift={shift} initial={strategy} label={`Apply ${STRATEGY_LABEL[strategy]}`} fixed primary={primary} />
}
