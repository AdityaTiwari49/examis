import { useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { enc, reportUrl } from '../api.js'
import { Empty, ErrorPanel, Loading, STRATEGY_LABEL } from '../components/ui.jsx'
import { doorPlanCsv } from '../doorPlanCsv.js'
import { useApi } from '../context.jsx'
import { YEAR_COLORS, layoutLabel, pct, prettyDate, thousands, yearLabel, yearOf } from '../format.js'
import SeatGrid from '../components/SeatGrid.jsx'

function ReportLinks({ date, shift, label, kind, excelKind = kind, room, examType }) {
  return <div className="report-links">
    <strong>{label}</strong>
    <a className="btn sm" aria-label={`${label} PDF`} href={reportUrl(date, shift, `${kind}.pdf`, room, examType)}>PDF</a>
    <a className="btn sm" aria-label={`${label} Excel`} href={reportUrl(date, shift, `${excelKind}.xlsx`, room, examType)}>Excel</a>
  </div>
}

export default function Plan() {
  const { date, shift } = useParams()
  const [params] = useSearchParams()
  const { data: p, error, loading, reload } = useApi(`/api/plan/${enc(date)}/${enc(shift)}`)
  const [hlPaper, setHlPaper] = useState(null)
  const [query, setQuery] = useState('')
  const [colorBy, setColorBy] = useState('paper')
  const [examType, setExamType] = useState('')

  if (loading && !p) return <Loading label="Loading seating plan…" />
  if (error) return <ErrorPanel error={error} onRetry={reload} />
  const sess = p.session
  const room = p.rooms.find((r) => r.room_no === params.get('room')) || p.rooms[0]

  return (
    <>
      <div className="page-head">
        <div>
          <div className="crumbs"><Link to="/">Sessions</Link> / {date} {shift}</div>
          <h1>{prettyDate(date)}, {shift}</h1>
          {sess && <p>{sess.papers} papers · {thousands(sess.candidates)} candidates
            {p.run && <> · generated with {STRATEGY_LABEL[p.run.strategy]} at {p.run.created_at}</>}</p>}
        </div>
        <div className="actions">
          <Link className="btn" to={`/compare/${enc(date)}/${enc(shift)}`}>Compare strategies</Link>
          <Link className="btn primary" to={`/generate/${enc(date)}/${enc(shift)}`}>
            {sess?.status === 'partial' ? 'Seat remaining papers' : p.rooms.length ? 'Regenerate / edit rooms' : 'Generate plan'}</Link>
        </div>
      </div>

      {sess?.status === 'outdated' && (
        <div className="flashes"><div className="flash warning">Students, schedule or rooms changed after this plan was generated. Generate again to apply the changes.</div></div>
      )}

      {!room ? (
        <section className="panel"><Empty title="No seating plan for this session yet">
          Press Generate plan above to choose the papers and rooms, then see the room-by-room layout and download the charts.</Empty></section>
      ) : (
        <>
          <section className="panel plan-downloads" id="downloads">
            <div className="panel-head">
              <h2>Exam downloads</h2>
              <div className="field">
                <label htmlFor="reports-exam-type">Exam type for mapping and distribution</label>
                <select id="reports-exam-type" value={examType} onChange={(event) => setExamType(event.target.value)}>
                  <option value="">General examination</option>
                  {(p.exam_types || []).map((type) => <option key={type}>{type}</option>)}
                </select>
              </div>
            </div>
            <div className="panel-body report-groups">
              <div>
                <h3>Whole session</h3>
                <ReportLinks date={date} shift={shift} label="Master seating plan" kind="notice-board" excelKind="master" />
                <ReportLinks date={date} shift={shift} label="Mapping sheets" kind="mapping" examType={examType} />
                <ReportLinks date={date} shift={shift} label="Distribution sheet" kind="distribution" examType={examType} />
                <ReportLinks date={date} shift={shift} label="All room memos" kind="memo" />
                <ReportLinks date={date} shift={shift} label="All door plans" kind="seating-chart" />
                <ReportLinks date={date} shift={shift} label="All attendance sheets" kind="attendance" />
                <button type="button" className="btn sm" onClick={() => {
                  const blob = new Blob([doorPlanCsv(p.rooms)], { type: 'text/csv' })
                  const link = document.createElement('a')
                  link.href = URL.createObjectURL(blob)
                  link.download = `CEMAS_${date}_${shift}_door-plan.csv`
                  link.click()
                  setTimeout(() => URL.revokeObjectURL(link.href), 1000)
                }}>Door plans (CSV)</button>
              </div>
              <div>
                <h3>Room {room.room_no}</h3>
                <ReportLinks date={date} shift={shift} label="Room memo" kind="memo" room={room.room_no} />
                <ReportLinks date={date} shift={shift} label="Door plan" kind="seating-chart" room={room.room_no} />
                <ReportLinks date={date} shift={shift} label="Attendance sheet" kind="attendance" room={room.room_no} />
              </div>
            </div>
          </section>
          <nav className="room-tabs" aria-label="Rooms">
            {p.rooms.map((r) => (
              <Link key={r.room_no} className="room-tab" to={`?room=${enc(r.room_no)}`}
                    aria-current={r.room_no === room.room_no ? 'page' : undefined}>
                <strong>{r.room_no}</strong><small className="muted">{r.occupied}/{r.rows * r.cols}</small>
              </Link>
            ))}
          </nav>

          <div className="plan-layout">
            <section className="panel hall-panel">
              <div className="hall-head">
                <div>
                  <h2>Room {room.room_no}</h2>
                  <div className="meta">Block {room.block || '—'} · {room.rows} rows × {room.cols} columns, {layoutLabel(room.layout, room.cols)}
                    {room.minimum_colors && ` · χ = ${room.minimum_colors}`}
                    {room.layout && !room.aisle_adjacent ? ' (aisles not counted as neighbours)' : ''} · {room.occupied} of {room.rows * room.cols} seats used</div>
                </div>
                <div className="hall-tools">
                <div className="segmented" role="group" aria-label="Colour seats by">
                  <button type="button" aria-pressed={colorBy === 'paper'} onClick={() => { setColorBy('paper'); setHlPaper(null) }}>Colour by paper</button>
                  <button type="button" aria-pressed={colorBy === 'year'} onClick={() => { setColorBy('year'); setHlPaper(null) }}>Colour by year</button>
                </div>
                <div className="seat-find" role="search">
                  <label className="sr-only" htmlFor="find">Find a roll number in this room</label>
                  <input id="find" type="search" placeholder="Find roll number in room" autoComplete="off"
                         value={query} onChange={(e) => setQuery(e.target.value)} />
                </div>
                </div>
              </div>
              <SeatGrid room={room} colors={p.colors} hlPaper={hlPaper} query={query} colorBy={colorBy} />
            </section>

            <aside className="side">
              <section className="panel">
                <div className="panel-head"><h2>{colorBy === 'year' ? 'Years in this room' : 'Papers in this room'}</h2>
                  <span className="muted">{colorBy === 'year' ? new Set(room.seats.map((x) => x.year)).size : room.papers.length}</span></div>
                <div className="panel-body" style={{ padding: 10 }}>
                  {colorBy === 'year' ? (
                    <ul className="legend">
                      {[...new Set(room.seats.map((x) => x.year))].sort().map((y) => {
                        const inYear = room.papers.filter((pp) => yearOf(pp.semester) === y)
                        return (
                          <li key={y} tabIndex={0} style={{ '--bg': YEAR_COLORS[y]?.bg, '--ink-c': YEAR_COLORS[y]?.ink }}
                              onMouseEnter={() => setHlPaper(`Y${y}`)} onMouseLeave={() => setHlPaper(null)}
                              onFocus={() => setHlPaper(`Y${y}`)} onBlur={() => setHlPaper(null)}>
                            <span className="sw" /><span className="code">{yearLabel(inYear[0]?.semester ?? y * 2)}</span>
                            <span className="cnt num">{room.seats.filter((x) => x.year === y).length}</span>
                            <span className="sub">{inYear.map((pp) => `${pp.code} (${pp.branch})`).join(', ')}</span>
                          </li>)
                      })}
                    </ul>
                  ) : (
                  <ul className="legend">
                    {room.papers.map((pp) => {
                      const col = p.colors[pp.code]
                      return (
                        <li key={pp.code} tabIndex={0} style={{ '--bg': col.bg, '--ink-c': col.ink }}
                            onMouseEnter={() => setHlPaper(pp.code)} onMouseLeave={() => setHlPaper(null)}
                            onFocus={() => setHlPaper(pp.code)} onBlur={() => setHlPaper(null)}>
                          <span className="sw" /><span className="code">{pp.code}</span><span className="cnt num">{pp.count}</span>
                          <span className="sub">{pp.name} · {pp.branch} · {yearLabel(pp.semester)}</span>
                        </li>)
                    })}
                  </ul>
                  )}
                  <div className="legend-total"><span>Candidates</span><span className="num">{room.occupied}</span></div>
                </div>
              </section>

              {p.run && (
                <section className="panel">
                  <div className="panel-head"><h2>Session result</h2></div>
                  <div className="panel-body run-facts">
                    <div><span>Seated</span><strong className="num">{thousands(p.run.allocated)} / {thousands(p.run.candidates)}</strong></div>
                    <div><span>Rooms used</span><strong>{p.run.rooms_used}</strong></div>
                    <div><span>Utilisation</span><strong className="num">{pct(p.run.utilisation)}</strong></div>
                    <div><span>Same-paper neighbours</span><strong className={p.run.conflicts === 0 ? 'zero' : 'bad'}>{p.run.conflicts}</strong></div>
                    <div><span>Neighbour rule</span><strong className="small-strong">{p.run.diagonal ? 'Sides, front–back, diagonals' : 'Sides and front–back'}</strong></div>
                    <div><span>Left out (attendance)</span><strong className="small-strong">{p.run.cutoff != null ? `${p.run.excluded} below ${p.run.cutoff}%` : 'Rule off'}</strong></div>
                  </div>
                </section>
              )}
            </aside>
          </div>
        </>
      )}
    </>
  )
}
