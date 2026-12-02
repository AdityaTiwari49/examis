import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { enc } from '../api.js'
import { ErrorPanel, Loading, MiniMap } from '../components/ui.jsx'
import { useApi } from '../context.jsx'
import { colLetter, shortDate, weekday, yearLabel } from '../format.js'

export default function Lookup() {
  const [params, setParams] = useSearchParams()
  const query = (params.get('roll_no') || '').trim()
  const [roll, setRoll] = useState(query)
  useEffect(() => setRoll(query), [query])
  const { data, error, loading } = useApi(query ? `/api/lookup?roll_no=${enc(query)}` : null)

  const submit = (e) => {
    e.preventDefault()
    if (roll.trim()) setParams({ roll_no: roll.trim() })
  }
  const student = data?.student

  return (
    <>
      <section className="lookup-hero">
        <div>
          <h1>Find your examination seat</h1>
          <p>Enter your university roll number to see the room and seat for each of your papers. No sign-in needed.</p>
        </div>
        <form className="lookup-form" onSubmit={submit} role="search">
          <label htmlFor="roll_no">University roll number</label>
          <div className="row">
            <input id="roll_no" type="text" inputMode="numeric" autoComplete="off" required placeholder="e.g. 2519201000001"
                   value={roll} onChange={(e) => setRoll(e.target.value)} autoFocus={!query} />
            <button className="btn primary" type="submit">Find seat</button>
          </div>
        </form>
      </section>

      {loading && <Loading label="Looking up your seats…" />}
      {error && <ErrorPanel error={error} />}
      {data && !student && (
        <section className="panel not-found" role="alert">
          <h2>No student found for “{query}”</h2>
          <p className="muted">Check the 13-digit roll number printed on your admit card and try again. If it is correct, contact the examination cell.</p>
        </section>
      )}
      {student && (
        <>
          <section className="panel student-strip">
            <h2>{student.name}</h2>
            <span className="roll">{student.roll_no}</span>
            <span>{student.branch} · {yearLabel(student.semester)}, semester {student.semester}{student.section && ` · Section ${student.section}`}</span>
            {student.attendance != null && <span>Attendance {student.attendance}%</span>}
            <span>{data.papers.length} paper{data.papers.length === 1 ? '' : 's'} scheduled</span>
          </section>
          {data.eligibility?.debarred && (
            <section className="panel not-found" role="alert" style={{ marginTop: 16 }}>
              <h2>Not eligible to sit the examination</h2>
              <p className="muted">Your attendance is {data.eligibility.attendance}%, below the required {data.eligibility.cutoff}%,
                so no seat has been allotted. Contact your class coordinator or the examination cell if this is wrong.</p>
            </section>
          )}
          {data.papers.length ? (
            <div className="exam-list">
              {data.papers.map((x) => (
                <article key={`${x.exam_date}-${x.shift}`} className="panel exam">
                  <div className="when"><strong>{shortDate(x.exam_date)}</strong><span>{weekday(x.exam_date)} · {x.shift}</span></div>
                  <div className="paper"><strong>{x.subject_code}</strong><span>{x.subject_name}</span></div>
                  {x.room_no ? (
                    <>
                      <div className="where">
                        <div><span>Room</span><strong>{x.room_no}</strong></div>
                        <div className="seat-no"><span>Seat</span><strong>{x.seat_label}</strong></div>
                        <div><span>Block</span><strong>{x.block || '—'}</strong></div>
                      </div>
                      <MiniMap rows={x.rows} cols={x.cols} layout={x.layout} highlight={[x.seat_row, x.seat_col]}
                               label={`Room ${x.room_no} map, your seat ${x.seat_label} is in column ${colLetter(x.seat_col)}, row ${x.seat_row + 1} from the front`} />
                    </>
                  ) : (<><div className="not-yet">{data.eligibility?.debarred ? 'Not eligible (attendance)' : 'Seat not allotted yet'}</div><div /></>)}
                </article>
              ))}
            </div>
          ) : (
            <section className="panel"><div className="empty"><p>No papers are scheduled for {student.branch} semester {student.semester} yet.</p></div></section>
          )}
        </>
      )}
    </>
  )
}
