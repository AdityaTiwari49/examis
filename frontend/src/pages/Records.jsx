import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { enc } from '../api.js'
import { Empty, ErrorPanel, Loading } from '../components/ui.jsx'
import { useApi } from '../context.jsx'
import { layoutLabel, roomGeometry, thousands } from '../format.js'

const TABS = [['students', 'Students'], ['schedule', 'Schedule'], ['rooms', 'Rooms']]
const FILTERS = { students: ['branch', 'semester'], schedule: ['exam_date', 'shift', 'branch'], rooms: ['block'] }
const PLACEHOLDER = { students: 'Roll number or name', schedule: 'Subject code or name', rooms: 'Room number' }

export default function Records() {
  const [params, setParams] = useSearchParams()
  const tab = TABS.some(([t]) => t === params.get('tab')) ? params.get('tab') : 'students'
  const qs = new URLSearchParams(params)
  qs.delete('tab')
  const { data, error, loading, reload } = useApi(`/api/records/${tab}?${qs.toString()}`)

  const [draft, setDraft] = useState({})
  useEffect(() => {
    const d = { q: params.get('q') || '' }
    FILTERS[tab].forEach((f) => { d[f] = params.get(f) || '' })
    setDraft(d)
  }, [params, tab])

  const apply = (e) => {
    e.preventDefault()
    const next = { tab }
    Object.entries(draft).forEach(([k, v]) => { if (v) next[k] = v })
    setParams(next)
  }
  const goPage = (p) => { const n = new URLSearchParams(params); n.set('page', p); setParams(n) }
  const filtered = !!(params.get('q') || FILTERS[tab].some((f) => params.get(f)))
  const opts = data?.opts || {}
  const select = (name, label, options, all, fmt = (x) => x) => (
    <div className="field"><label htmlFor={name}>{label}</label>
      <select id={name} value={draft[name] || ''} onChange={(e) => setDraft({ ...draft, [name]: e.target.value })}>
        <option value="">{all}</option>
        {(options || []).map((o) => <option key={o} value={o}>{fmt(o)}</option>)}
      </select></div>
  )

  return (
    <>
      <div className="page-head">
        <div><h1>Records</h1><p>Everything stored in the central database. Search and filter, then correct mistakes by re-uploading the file.</p></div>
      </div>
      <nav className="tabs" aria-label="Record type">
        {TABS.map(([t, label]) => (
          <Link key={t} to={`/records?tab=${t}`} aria-current={t === tab ? 'page' : undefined}>
            {label}{data && <span className="count">{thousands(data.counts[t])}</span>}
          </Link>
        ))}
      </nav>

      <section className="panel">
        <form className="filters" onSubmit={apply}>
          <div className="field grow"><label htmlFor="q">Search</label>
            <input id="q" type="search" placeholder={PLACEHOLDER[tab]} value={draft.q || ''}
                   onChange={(e) => setDraft({ ...draft, q: e.target.value })} /></div>
          {tab !== 'rooms' && select('branch', 'Branch', opts.branches, 'All branches')}
          {tab === 'students' && select('semester', 'Semester', opts.semesters, 'All', (s) => `Semester ${s}`)}
          {tab === 'schedule' && select('exam_date', 'Date', opts.dates, 'All dates')}
          {tab === 'schedule' && select('shift', 'Shift', opts.shifts, 'Both')}
          {tab === 'rooms' && select('block', 'Block', opts.blocks, 'All blocks')}
          <button className="btn primary" type="submit">Apply</button>
          {filtered && <Link className="btn" to={`/records?tab=${tab}`}>Reset</Link>}
        </form>

        {loading && !data && <Loading />}
        {error && <div className="panel-body"><ErrorPanel error={error} onRetry={reload} /></div>}
        {data && data.items.length > 0 && (
          <>
            <div className="table-wrap">
              <table className="data">
                {tab === 'students' && <>
                  <thead><tr><th>Roll number</th><th>Name</th><th>Branch</th><th className="r">Semester</th><th>Section</th><th className="r">Attendance</th><th /></tr></thead>
                  <tbody>{data.items.map((r) => (
                    <tr key={r.roll_no}><td className="roll">{r.roll_no}</td><td>{r.name}</td><td>{r.branch}</td>
                      <td className="r num">{r.semester}</td><td>{r.section || '—'}</td>
                      <td className="r num">{r.attendance == null ? '—' : `${r.attendance}%`}</td>
                      <td className="r"><Link to={`/lookup?roll_no=${enc(r.roll_no)}`}>Seats</Link></td></tr>))}</tbody>
                </>}
                {tab === 'schedule' && <>
                  <thead><tr><th>Date</th><th>Shift</th><th>Code</th><th>Subject</th><th>Branch</th><th className="r">Semester</th><th className="r">Candidates</th></tr></thead>
                  <tbody>{data.items.map((r) => (
                    <tr key={r.id}><td className="num">{r.exam_date}</td><td>{r.shift}</td><td><strong>{r.subject_code}</strong></td>
                      <td>{r.subject_name}</td><td>{r.branch}</td><td className="r num">{r.semester}</td>
                      <td className="r num">{r.candidates}</td></tr>))}</tbody>
                </>}
                {tab === 'rooms' && <>
                  <thead><tr><th>Room</th><th>Block</th><th className="r">Rows</th><th className="r">Columns</th><th className="r">Seats</th><th className="r">Priority</th><th>Seating</th><th>Layout</th></tr></thead>
                  <tbody>{data.items.map((r) => (
                    <tr key={r.room_no}><td><strong>{r.room_no}</strong></td><td>{r.block || '—'}</td>
                      <td className="r num">{r.rows}</td><td className="r num">{r.cols}</td><td className="r num">{r.seats}</td>
                      <td className="r num">{r.priority}</td>
                      <td>{layoutLabel(r.layout, r.cols)}{r.layout && !r.aisle_adjacent && <small className="muted"><br />aisles not neighbours</small>}</td>
                      <td><RoomThumb room={r} /></td></tr>))}</tbody>
                </>}
              </table>
            </div>
            <div className="pager">
              <span>Showing {(data.page - 1) * data.per_page + 1}–{(data.page - 1) * data.per_page + data.items.length} of {thousands(data.total)}</span>
              {data.pages > 1 && (
                <div className="actions">
                  {data.page > 1 && <button className="btn sm" onClick={() => goPage(data.page - 1)}>Previous</button>}
                  <span style={{ alignSelf: 'center' }}>Page {data.page} of {data.pages}</span>
                  {data.page < data.pages && <button className="btn sm" onClick={() => goPage(data.page + 1)}>Next</button>}
                </div>
              )}
            </div>
          </>
        )}
        {data && data.items.length === 0 && (filtered
          ? <Empty title="No matching records" actions={<Link className="btn" to={`/records?tab=${tab}`}>Reset filters</Link>}>Try a shorter search or clear the filters.</Empty>
          : <Empty title="Nothing stored yet" actions={<Link className="btn primary" to="/upload">Go to upload</Link>}>Upload a file to see records here.</Empty>)}
      </section>
    </>
  )
}

function RoomThumb({ room }) {
  const geo = roomGeometry(room.layout, room.cols, '6px', '4px')
  const cells = []
  for (let r = 0; r < room.rows; r++)
    for (let c = 0; c < room.cols; c++) cells.push(<i key={`${r}-${c}`} style={{ gridRow: r + 1, gridColumn: geo.gridCol(c) }} />)
  return <div className="mini thumb" title={`${room.rows} rows × ${room.cols} columns`} style={{ gridTemplateColumns: geo.template }}>{cells}</div>
}
