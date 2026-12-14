import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, enc } from '../api.js'
import RoomEditor from '../components/RoomEditor.jsx'
import SeatGrid from '../components/SeatGrid.jsx'
import { ErrorPanel, Loading, STRATEGY_LABEL, STRATEGY_ORDER } from '../components/ui.jsx'
import { useApi, useFlash } from '../context.jsx'
import { layoutLabel, ms, pct, prettyDate, thousands, yearLabel } from '../format.js'

/**
 * Generation page: choose which papers of the session to seat now (a batch), choose and design
 * the rooms, preview the strategies, then generate. Rooms holding another batch of the same
 * session are not offered (separate rooms per batch).
 */
export default function Generate() {
  const { date, shift } = useParams()
  const navigate = useNavigate()
  const { flash } = useFlash()
  const { data, error, loading, reload } = useApi(`/api/generate/${enc(date)}/${enc(shift)}/setup`)
  const [papers, setPapers] = useState(null)         // Set of selected codes
  const [rooms, setRooms] = useState(null)           // Set of selected room numbers
  const [strategy, setStrategy] = useState('graph_coloring')
  const [preview, setPreview] = useState(null)
  const [previewRoomNo, setPreviewRoomNo] = useState('')
  const [strictColors, setStrictColors] = useState('')
  const [pattern, setPattern] = useState(null)
  const [busy, setBusy] = useState('')
  const [editor, setEditor] = useState('')
  const [roomToEdit, setRoomToEdit] = useState('')

  // default selection: papers not yet seated (or all if none seated); all rooms free for that selection
  useEffect(() => {
    if (!data || papers) return
    const notSeated = data.papers.filter((p) => p.seated === 0).map((p) => p.code)
    setPapers(new Set(notSeated.length ? notSeated : data.papers.map((p) => p.code)))
  }, [data, papers])

  const busyRoom = useMemo(() => {
    // room -> papers of OTHER batches in it (only relevant when not all papers are selected)
    const map = {}
    if (!data || !papers) return map
    const all = papers.size === data.papers.length
    if (data.whole_plan) return map            // a whole-session plan is cleared by the first batch
    data.rooms.forEach((r) => {
      const others = r.papers_here.filter((c) => !papers.has(c))
      if (!all && others.length) map[r.room_no] = others
    })
    return map
  }, [data, papers])

  useEffect(() => {
    if (!data || !papers) return
    setRooms((prev) => {
      const free = data.rooms.filter((r) => !busyRoom[r.room_no]).map((r) => r.room_no)
      if (!prev) return new Set(free)
      return new Set([...prev].filter((r) => free.includes(r)))
    })
    setPreview(null)
    setPattern(null)
  }, [data, papers, busyRoom])

  if (loading && !data) return <Loading label="Loading session…" />
  if (error) return <ErrorPanel error={error} onRetry={reload} />
  if (!papers || !rooms) return <Loading />

  const selPapers = data.papers.filter((p) => papers.has(p.code))
  const selRooms = data.rooms.filter((r) => rooms.has(r.room_no))
  const students = selPapers.reduce((a, p) => a + p.eligible, 0)
  const seats = selRooms.reduce((a, r) => a + r.seats, 0)
  const roomColorCounts = [...new Set(selRooms.map((room) => room.minimum_colors))].sort((a, b) => a - b)
  const previewRoom = preview?.graph_rooms?.find((room) => room.room_no === previewRoomNo) || preview?.graph_rooms?.[0]
  const allPapers = papers.size === data.papers.length
  const s = data.settings
  const editRoom = data.rooms.find((room) => room.room_no === roomToEdit)
  const adding = editor.startsWith('add')
  const editing = editor.startsWith('edit')
  const showEditor = editor === 'add-one' || editor === 'add-many' || editor === 'edit-many'
    || (editor === 'edit-one' && editRoom)

  const toggle = (set, setter, key) => {
    const n = new Set(set)
    if (n.has(key)) n.delete(key); else n.add(key)
    setter(n)
  }
  const body = () => ({
    exam_date: date, shift, papers: allPapers ? null : [...papers], rooms: [...rooms],
  })

  const runPreview = async () => {
    setPattern(null)
    setBusy('preview')
    try { setPreview(await api.post('/api/generate/preview', body())) } catch (err) { flash(err.message, 'error') } finally { setBusy('') }
  }
  async function showColorPattern() {
    setBusy('pattern')
    try {
      const sheet = await api.post('/api/designer/color-pattern', {
        room_no: previewRoom.room_no, colors: strictColors === '' ? null : Number(strictColors),
      })
      setPattern(sheet)
    } catch (problem) {
      flash(problem.message, 'error')
    } finally {
      setBusy('')
    }
  }
  const generate = async () => {
    setBusy('generate')
    try {
      const res = await api.post('/api/generate', { ...body(), strategy })
      flash(res.message, res.level)
      navigate(`/plan/${enc(date)}/${enc(shift)}`)
    } catch (err) { flash(err.message, 'error') } finally { setBusy('') }
  }

  return (
    <>
      <div className="page-head">
        <div>
          <div className="crumbs"><Link to="/">Sessions</Link> / {date} {shift} / Generate</div>
          <h1>Generate seating — {prettyDate(date)}, {shift}</h1>
          <p>Seat all papers together, or pick some papers now and the rest later — each batch gets its own rooms.
            Rules: {s.diagonal_rule ? 'side, front–back and diagonal neighbours' : 'side and front–back neighbours'}
            {s.attendance_rule ? `, attendance ≥ ${s.attendance_cutoff}%` : ', attendance rule off'}.</p>
        </div>
        <div className="actions">
          <Link className="btn" to={`/plan/${enc(date)}/${enc(shift)}`}>View current plan</Link>
        </div>
      </div>

      <div className="stack">
        {/* ---------------- 1. Papers ---------------- */}
        <section className="panel">
          <div className="panel-head">
            <div><h2>1. Papers to seat now</h2><p>{papers.size} of {data.papers.length} selected · {thousands(students)} eligible students</p></div>
            <div className="actions">
              <button type="button" className="btn sm" onClick={() => setPapers(new Set(data.papers.filter((p) => p.seated === 0).map((p) => p.code)))}>Not yet seated</button>
              <button type="button" className="btn sm" onClick={() => setPapers(new Set(data.papers.map((p) => p.code)))}>All papers</button>
              <button type="button" className="btn sm" onClick={() => setPapers(new Set())}>Clear</button>
            </div>
          </div>
          <div className="table-wrap">
            <table className="data">
              <thead><tr><th /><th>Paper</th><th>Subject</th><th>Class</th><th className="r">Eligible</th><th className="r">Detained</th><th>Current plan</th></tr></thead>
              <tbody>
                {data.papers.map((p) => (
                  <tr key={p.code} className="clickable" onClick={() => toggle(papers, setPapers, p.code)}>
                    <td><input type="checkbox" checked={papers.has(p.code)} readOnly aria-label={`Select ${p.code}`} /></td>
                    <td><strong>{p.code}</strong></td><td>{p.name}</td>
                    <td>{p.classes.map((c) => `${c.branch} · ${yearLabel(c.semester)}`).join(', ')}</td>
                    <td className="r num">{p.eligible}</td>
                    <td className={`r num ${p.debarred ? 'bad' : ''}`}>{p.debarred}</td>
                    <td>{p.seated ? <span className="badge allocated">{p.seated} seated · {p.rooms.join(', ')}</span>
                      : <span className="badge pending">Not seated</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!allPapers && papers.size > 0 && data.whole_plan && (
            <div className="panel-body"><small className="muted">The current plan seats the whole session together. Seating a batch clears it and starts afresh: only the selected papers are seated, from the first rooms; seat the other papers as later batches.</small></div>
          )}
          {!allPapers && papers.size > 0 && !data.whole_plan && data.papers.some((p) => papers.has(p.code) && p.seated) && (
            <div className="panel-body"><small className="muted">Selected papers that are already seated will be re-seated; other papers keep their seats.</small></div>
          )}
        </section>

        {/* ---------------- 2. Rooms ---------------- */}
        <section className="panel">
          <div className="panel-head">
            <div>
              <h2>2. Rooms</h2>
              {!!roomColorCounts.length && <p>Minimum colors (χ): {roomColorCounts.join(', ')} across selected rooms.</p>}
            </div>
            <div className="actions">
              <button type="button" className="btn sm primary" aria-expanded={adding} aria-controls={adding ? 'room-management' : undefined}
                onClick={() => setEditor(adding ? '' : 'add')}>Add room</button>
              <button type="button" className="btn sm" disabled={!data.rooms.length}
                aria-expanded={editing} aria-controls={editing ? 'room-management' : undefined}
                onClick={() => setEditor(editing ? '' : 'edit')}>Edit room</button>
            </div>
          </div>
          {editor && (
            <div className="panel-body form-stack" id="room-management">
              <div className="actions">
                <button type="button" className="btn sm" aria-pressed={editor.endsWith('-one')}
                  onClick={() => setEditor(adding ? 'add-one' : 'edit-one')}>{adding ? 'Add one room' : 'Edit one room'}</button>
                <button type="button" className="btn sm" aria-pressed={editor.endsWith('-many')}
                  onClick={() => setEditor(adding ? 'add-many' : 'edit-many')}>{adding ? 'Add multiple rooms' : 'Edit multiple rooms'}</button>
              </div>
              {editor === 'edit-one' && <div className="field">
                <label htmlFor="room-to-edit">Room to edit</label>
                <select id="room-to-edit" value={editRoom ? roomToEdit : ''} onChange={(event) => setRoomToEdit(event.target.value)}>
                  <option value="">Choose a room</option>
                  {data.rooms.map((room) => <option key={room.room_no} value={room.room_no}>{room.room_no}</option>)}
                </select>
              </div>}
              {showEditor && <RoomEditor key={editor === 'edit-one' ? editRoom.room_no : editor}
                room={editor === 'edit-one' ? editRoom : null} addMany={editor === 'add-many'}
                groupRooms={editor === 'edit-many' ? data.rooms : null} onCancel={() => setEditor('')}
                onSaved={(addedRooms) => {
                  setEditor('')
                  if (addedRooms.length) setRooms((previous) => new Set([...previous, ...addedRooms]))
                  reload()
                }} />}
            </div>
          )}
          <details className="seating-room-selection">
            <summary>
              Rooms for this seating plan
              <span>{rooms.size} selected · {thousands(seats)} seats for {thousands(students)} students
                {seats < students && <span className="bad"> · {thousands(students - seats)} more seats needed</span>}</span>
            </summary>
            <div className="filters">
              <button type="button" className="btn sm" onClick={() => setRooms(new Set(data.rooms
                .filter((room) => !busyRoom[room.room_no]).map((room) => room.room_no)))}>All free rooms</button>
              <button type="button" className="btn sm" onClick={() => setRooms(new Set())}>Clear selection</button>
            </div>
            <div className="table-wrap">
              <table className="data">
                <thead><tr><th scope="col">Use</th><th scope="col">Room</th><th scope="col">Layout</th>
                  <th scope="col">Minimum colors (χ)</th><th scope="col" className="r">Seats</th></tr></thead>
                <tbody>
                  {data.rooms.map((room) => <tr key={room.room_no}>
                    <td><input type="checkbox" checked={rooms.has(room.room_no)} disabled={!!busyRoom[room.room_no]}
                      aria-label={`Use room ${room.room_no} for seating`} onChange={() => toggle(rooms, setRooms, room.room_no)} /></td>
                    <td><strong>{room.room_no}</strong>
                      {busyRoom[room.room_no] && <><br /><small className="bad">Used by {busyRoom[room.room_no].join(', ')}</small></>}</td>
                    <td>{room.rows} × {room.cols} · {layoutLabel(room.layout, room.cols)}
                      {room.row_bands && <><br /><small>Row bands {room.row_bands}</small></>}</td>
                    <td>{room.minimum_colors}<br /><small>Up to {room.minimum_colors} papers per room for the simple pattern</small></td>
                    <td className="r num">{room.seats}</td>
                  </tr>)}
                  {!data.rooms.length && <tr><td colSpan={5}>Add a room to use it for seating.</td></tr>}
                </tbody>
              </table>
            </div>
          </details>
        </section>

        {/* ---------------- 3. Generate ---------------- */}
        <section className="panel">
          <div className="panel-head"><div><h2>3. Generate</h2><p>Preview runs all three strategies on exactly this selection; nothing is saved until you generate.</p></div></div>
          <div className="panel-body form-stack">
            <div className="actions">
              <label className="sr-only" htmlFor="g-strategy">Strategy</label>
              <select id="g-strategy" value={strategy} onChange={(e) => setStrategy(e.target.value)} style={{ width: 'auto' }}>
                {STRATEGY_ORDER.map((k) => <option key={k} value={k}>{STRATEGY_LABEL[k]}</option>)}
              </select>
              <button type="button" className="btn" onClick={runPreview} disabled={!papers.size || !rooms.size || !!busy}>
                {busy === 'preview' ? 'Running…' : 'Preview strategies'}</button>
              <button type="button" className="btn primary" onClick={generate} disabled={!papers.size || !rooms.size || !!busy}>
                {busy === 'generate' ? 'Generating…' : allPapers ? 'Generate seating for the whole session' : `Generate seating for ${papers.size} paper${papers.size === 1 ? '' : 's'}`}</button>
            </div>
            {preview && (
              <div className="compare-grid">
                {preview.order.map((k) => {
                  const m = preview.metrics[k]
                  return (
                    <button type="button" key={k} onClick={() => setStrategy(k)}
                            className={`panel strat pick ${strategy === k ? 'picked' : ''} ${k === 'graph_coloring' ? 'best' : ''}`}>
                      <h3>{STRATEGY_LABEL[k]}</h3>
                      <div><div className={`big ${m.total_conflicts === 0 ? 'zero' : 'bad'}`}>{thousands(m.total_conflicts)}</div>
                        <small>same-paper neighbours</small></div>
                      <div className="facts">
                        <div><span>Seated</span><strong className={m.unallocated_count ? 'bad' : ''}>{m.allocated_count} / {m.candidates_count}</strong></div>
                        <div><span>Rooms used</span><strong>{m.rooms_used}</strong></div>
                        <div><span>Utilisation</span><strong>{pct(m.utilisation_pct)}</strong></div>
                        <div><span>Time</span><strong>{ms(m.runtime_ms)}</strong></div>
                      </div>
                    </button>
                  )
                })}
              </div>
            )}
            {previewRoom && <section className="panel">
              <div className="panel-head">
                <div><h3>Graph Coloring seating preview</h3>
                  <p>{previewRoom.room_no} · Minimum colors (χ): {previewRoom.minimum_colors} ·
                    {' '}{pattern ? pattern.conflicts : preview.metrics.graph_coloring.total_conflicts} same-paper conflicts
                    {pattern ? ' in this pattern' : ' across the proposed plan'}</p></div>
                <div className="field">
                  <label htmlFor="graph-preview-room">Preview room</label>
                  <select id="graph-preview-room" value={previewRoom.room_no} disabled={!!busy} onChange={(event) => {
                    setPreviewRoomNo(event.target.value)
                    setStrictColors('')
                    setPattern(null)
                  }}>
                    {preview.graph_rooms.map((room) => <option key={room.room_no}>{room.room_no}</option>)}
                  </select>
                </div>
              </div>
              <div className="filters">
                <div className="field"><label htmlFor="graph-preview-colors">Pattern colors (blank for minimum)</label>
                  <input id="graph-preview-colors" type="number" min={previewRoom.minimum_colors} max={previewRoom.rows * previewRoom.cols}
                    value={strictColors} onChange={(event) => setStrictColors(event.target.value)} /></div>
                <button type="button" className="btn sm" onClick={showColorPattern} disabled={!!busy}>Preview color pattern</button>
                {pattern && <button type="button" className="btn sm" onClick={() => setPattern(null)}>Show student seats</button>}
              </div>
              <div className="panel-body">
                <p className="muted">{pattern ? `${pattern.colors_used} colors in this pattern` :
                  `${previewRoom.seats.length} students seated in this room`}</p>
                <SeatGrid room={pattern ? { ...previewRoom, seats: pattern.seats } : previewRoom}
                  colors={pattern?.colors || preview.colors} />
              </div>
            </section>}
          </div>
        </section>
      </div>
    </>
  )
}
