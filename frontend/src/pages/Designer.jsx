import { useMemo, useState } from 'react'
import { api } from '../api.js'
import SeatGrid from '../components/SeatGrid.jsx'
import { MiniMap, STRATEGY_LABEL } from '../components/ui.jsx'
import { useAuth, useFlash } from '../context.jsx'
import { ms, pct, thousands } from '../format.js'

const PRESETS = ['2-2-2', '2-3-2', '3-3', '3-2-3', '3-3-3', '2-2-2-2']
const EXAMPLE = [
  { code: 'BCS301', count: 60 }, { code: 'BAI301', count: 55 },
  { code: 'BEC301', count: 40 }, { code: 'BME301', count: 30 },
]

/** Split a layout text into widths; returns null when it is not a valid bench pattern. */
const widths = (text) => {
  const parts = String(text).split(/[-,\s]+/).filter(Boolean).map(Number)
  return parts.length > 1 && parts.every((n) => Number.isInteger(n) && n > 0 && n <= 10) ? parts : null
}

/**
 * Door Plan CSV (college format), one block per room, laid out like the hall on screen:
 * FRONT at the top, bench groups as COLUMN 1/2/3 with an empty aisle cell between them,
 * the papers above each seat column, then every seat as "A1, roll number", then the counts.
 */
function toCsv(result, strategy) {
  const esc = (v) => {
    const t = String(v ?? '')
    return /[",\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t
  }
  const { rows: nRows, cols: nCols, layout } = result.room
  const benches = widths(layout) || Array.from({ length: nCols }, () => 1)
  const letter = (c) => {
    let s = ''
    let n = c + 1
    while (n) { const r = (n - 1) % 26; s = String.fromCharCode(65 + r) + s; n = Math.floor((n - 1) / 26) }
    return s
  }
  const groups = []
  let c0 = 0
  benches.forEach((w) => { groups.push(Array.from({ length: w }, (_, i) => c0 + i)); c0 += w })

  const lines = []
  const used = result.rooms.filter((r) => result.placements[strategy].some((p) => p.room === r))
  used.forEach((room) => {
    const seats = new Map(result.placements[strategy].filter((p) => p.room === room).map((p) => [`${p.row},${p.col}`, p]))
    const width = nCols * 2 + groups.length - 1
    const row = (cells) => lines.push(cells.map(esc).join(','))
    const perSeatCols = (fn) => {
      const out = []
      groups.forEach((g, gi) => {
        if (gi) out.push('')
        g.forEach((c) => out.push(...fn(c)))
      })
      return out
    }
    row([`DOOR PLAN (ROOM WISE) - ${room}`])
    row([`${result.room.label}${result.room.layout && !result.room.aisle_adjacent ? ' (aisles not counted as neighbours)' : ''}`])
    row(['FRONT - INVIGILATOR DESK', ...Array(width - 1).fill('')])
    const colHead = []
    groups.forEach((g, gi) => {
      if (gi) colHead.push('')
      colHead.push(`COLUMN ${gi + 1}`, ...Array(g.length * 2 - 1).fill(''))
    })
    row(colHead)
    row(perSeatCols((c) => {
      const codes = [...new Set([...seats.values()].filter((p) => p.col === c).map((p) => p.subject_code))].sort()
      return [codes.join(' / '), '']
    }))
    for (let r = 0; r < nRows; r++) {
      row(perSeatCols((c) => [`${letter(c)}${r + 1}`, seats.get(`${r},${c}`)?.roll_no || '']))
    }
    row([])
    row(['Paper', 'Students'])
    const counts = {}
    seats.forEach((p) => { counts[p.subject_code] = (counts[p.subject_code] || 0) + 1 })
    Object.keys(counts).sort().forEach((code) => row([code, counts[code]]))
    row(['TOTAL', seats.size])
    row([])
    row([])
  })
  return lines.join('\n')
}

export default function Designer() {
  const { user } = useAuth()
  const { flash } = useFlash()
  const [rows, setRows] = useState(8)
  const [style, setStyle] = useState('benches')        // 'single' | 'benches'
  const [cols, setCols] = useState(6)
  const [layout, setLayout] = useState('2-3-2')
  const [aisleAdjacent, setAisleAdjacent] = useState(false)
  const [diagonal, setDiagonal] = useState(true)
  const [papers, setPapers] = useState(EXAMPLE)
  const [roomsWanted, setRoomsWanted] = useState('')
  const [result, setResult] = useState(null)
  const [busy, setBusy] = useState(false)
  const [view, setView] = useState({ strategy: 'cagi', room: 0 })
  const [save, setSave] = useState({ room_no: '', block: '', priority: 1 })

  const bench = style === 'benches' ? widths(layout) : null
  const seatCols = bench ? bench.reduce((a, b) => a + b, 0) : Number(cols) || 0
  const capacity = (Number(rows) || 0) * seatCols
  const totalStudents = papers.reduce((a, p) => a + (Number(p.count) || 0), 0)
  const layoutText = bench ? bench.join('-') : ''
  const layoutValid = style === 'single' || !!bench
  const shapeOk = layoutValid && rows >= 1 && rows <= 40 && seatCols >= 1 && seatCols <= 40

  const request = () => ({
    rows: Number(rows), cols: seatCols, layout: layoutText,
    aisle_adjacent: style === 'single' ? true : aisleAdjacent,
  })

  const run = async (e) => {
    e?.preventDefault()
    setBusy(true)
    try {
      const res = await api.post('/api/designer/simulate', {
        ...request(), papers: papers.map((p) => ({ code: p.code, count: Number(p.count) })),
        rooms: roomsWanted ? Number(roomsWanted) : null, diagonal,
      })
      setResult(res)
      setView({ strategy: 'cagi', room: 0 })
    } catch (err) {
      flash(err.message, 'error')
    } finally {
      setBusy(false)
    }
  }

  const saveRoom = async (e) => {
    e.preventDefault()
    try {
      const res = await api.post('/api/designer/save-room', { ...request(), ...save })
      flash(res.message, 'success')
    } catch (err) {
      flash(err.message, 'error')
    }
  }

  const download = () => {
    const blob = new Blob([toCsv(result, view.strategy)], { type: 'text/csv' })
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = `seating-${result.room.layout || 'grid'}-${view.strategy}.csv`
    a.click()
    URL.revokeObjectURL(a.href)
  }

  const shownRoom = useMemo(() => {
    if (!result) return null
    const name = result.rooms[view.room] || result.rooms[0]
    const seats = result.placements[view.strategy].filter((p) => p.room === name)
    return { room_no: name, rows: result.room.rows, cols: result.room.cols, layout: result.room.layout,
             aisle_adjacent: result.room.aisle_adjacent, seats, occupied: seats.length }
  }, [result, view])

  const setPaper = (i, key, value) => setPapers(papers.map((p, j) => (j === i ? { ...p, [key]: value } : p)))
  const usedRooms = result ? new Set(result.placements[view.strategy].map((p) => p.room)) : new Set()

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Room designer</h1>
          <p>Describe any hall — single seats or benches for two or three students — add the papers and how many
            students write each, and see how every strategy would seat them. Nothing is stored unless you save the room.</p>
        </div>
      </div>

      <div className="designer">
        <form className="panel designer-form" onSubmit={run}>
          <div className="panel-head"><h2>1. The room</h2></div>
          <div className="panel-body form-stack">
            <div className="field-row">
              <div className="field"><label htmlFor="rows">Rows (front to back)</label>
                <input id="rows" type="number" min="1" max="40" value={rows} onChange={(e) => setRows(e.target.value)} /></div>
              {style === 'single' && (
                <div className="field"><label htmlFor="cols">Seats per row</label>
                  <input id="cols" type="number" min="1" max="40" value={cols} onChange={(e) => setCols(e.target.value)} /></div>
              )}
            </div>

            <fieldset className="choice">
              <legend>Seating</legend>
              <label className={style === 'single' ? 'on' : ''}>
                <input type="radio" name="style" checked={style === 'single'} onChange={() => setStyle('single')} />
                <strong>Single seats</strong><span>One student per desk, desks in a grid</span>
              </label>
              <label className={style === 'benches' ? 'on' : ''}>
                <input type="radio" name="style" checked={style === 'benches'} onChange={() => setStyle('benches')} />
                <strong>Benches</strong><span>Two or three students share a bench, aisles between benches</span>
              </label>
            </fieldset>

            {style === 'benches' && (
              <>
                <div className="field">
                  <label htmlFor="layout">Benches across one row (seats per bench, left to right)</label>
                  <input id="layout" type="text" value={layout} onChange={(e) => setLayout(e.target.value)}
                         aria-invalid={!bench} placeholder="e.g. 2-3-2" />
                  <div className="chips">
                    {PRESETS.map((p) => (
                      <button key={p} type="button" className={`chip ${layoutText === p ? 'on' : ''}`} onClick={() => setLayout(p)}>{p}</button>
                    ))}
                  </div>
                  {!bench && <small className="bad">Write bench sizes separated by dashes, e.g. 2-3-2 for a 2-seater, a 3-seater and a 2-seater.</small>}
                </div>
                <label className="check">
                  <input type="checkbox" checked={aisleAdjacent} onChange={(e) => setAisleAdjacent(e.target.checked)} />
                  Treat students on either side of an aisle as neighbours
                </label>
              </>
            )}

            <label className="check">
              <input type="checkbox" checked={diagonal} onChange={(e) => setDiagonal(e.target.checked)} />
              Also keep the same paper apart diagonally (needs at least 4 papers per room)
            </label>

            {shapeOk && (
              <div className="room-preview">
                <MiniMap rows={Number(rows)} cols={seatCols} layout={layoutText} label="Room shape preview" />
                <p><strong>{capacity}</strong> seats per room<br />
                  <span className="muted">{rows} rows × {seatCols} seats{bench ? `, benches ${layoutText}` : ''}</span></p>
              </div>
            )}
          </div>

          <div className="panel-head"><h2>2. The papers</h2><span className="muted num">{thousands(totalStudents)} students</span></div>
          <div className="panel-body form-stack">
            <div className="paper-rows">
              {papers.map((p, i) => (
                <div className="paper-row" key={i}>
                  <input aria-label={`Paper ${i + 1} code`} type="text" value={p.code} placeholder="Paper code"
                         onChange={(e) => setPaper(i, 'code', e.target.value.toUpperCase())} />
                  <input aria-label={`Paper ${i + 1} students`} type="number" min="1" value={p.count} placeholder="Students"
                         onChange={(e) => setPaper(i, 'count', e.target.value)} />
                  <button type="button" className="btn sm" aria-label={`Remove paper ${i + 1}`}
                          onClick={() => setPapers(papers.filter((_, j) => j !== i))} disabled={papers.length === 1}>Remove</button>
                </div>
              ))}
            </div>
            <div className="actions">
              <button type="button" className="btn sm" onClick={() => setPapers([...papers, { code: `P${papers.length + 1}`, count: 30 }])}>Add paper</button>
              <button type="button" className="btn sm" onClick={() => setPapers(EXAMPLE)}>Use example</button>
            </div>
            <div className="field"><label htmlFor="nrooms">Number of rooms</label>
              <input id="nrooms" type="number" min="1" max="60" value={roomsWanted} onChange={(e) => setRoomsWanted(e.target.value)}
                     placeholder={capacity ? `Automatic (at least ${Math.max(1, Math.ceil(totalStudents / capacity))} by seat count)` : 'Automatic'} />
              <small className="muted">Leave blank and ExamEZ finds the fewest rooms that keep every rule; it tells you if that needs too many.</small>
            </div>
            <button className="btn primary" type="submit" disabled={busy || !shapeOk}>{busy ? 'Seating…' : 'Seat students'}</button>
          </div>
        </form>

        <div className="designer-out">
          {!result && (
            <section className="panel"><div className="empty">
              <h3>Your arrangement appears here</h3>
              <p>Set up the room and papers, then press Seat students. All three strategies run on the same input.</p>
            </div></section>
          )}
          {result && (
            <div className="stack">
              <div className="compare-grid">
                {result.order.map((key) => {
                  const m = result.metrics[key]
                  return (
                    <button key={key} type="button" onClick={() => setView({ ...view, strategy: key })}
                            className={`panel strat pick ${view.strategy === key ? 'picked' : ''} ${key === 'cagi' ? 'best' : ''}`}>
                      <h3>{STRATEGY_LABEL[key]}</h3>
                      <div>
                        <div className={`big ${m.total_conflicts === 0 ? 'zero' : 'bad'}`}>{thousands(m.total_conflicts)}</div>
                        <small>same-paper neighbours</small>
                      </div>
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
              {result.seats_total < result.students && (
                <div className="flash warning">Only {result.seats_total} seats for {result.students} students, so {result.students - result.seats_total} cannot
                  be seated in any arrangement. You need at least {result.min_rooms} rooms — leave Number of rooms blank to let ExamEZ choose.</div>
              )}
              {result.metrics.cagi.rule_stepped_down && (
                <div className="hint-box">With {Object.keys(result.colors).length} paper{Object.keys(result.colors).length === 1 ? '' : 's'} the diagonal rule
                  cannot be met in {result.rooms.length} room{result.rooms.length === 1 ? '' : 's'}, so CAGI used the standard alternating pattern instead:
                  no two students of one paper sit side by side or front–back, and {result.metrics.cagi.diagonal_conflicts} diagonal pair(s) remain.
                  {result.rooms_conflict_free.diagonal
                    ? ` To remove those too, use ${result.rooms_conflict_free.diagonal} rooms, or add papers (four or more mix best).`
                    : ' Removing them as well would need more than 60 rooms — add papers instead (four or more mix best).'}
                  {result.rooms_conflict_free.edge ? ` The alternating pattern alone needs ${result.rooms_conflict_free.edge} rooms.` : ''}</div>
              )}
              {result.metrics.cagi.lateral_conflicts > 0 && result.metrics.cagi.unallocated_count === 0 && (
                <div className="hint-box">The rooms are too full for one paper, so {result.metrics.cagi.lateral_conflicts} pair(s) of the same paper had to sit
                  side by side. One paper can fill at most half of a room without that. Leave Number of rooms blank (ExamEZ suggests {result.suggested_rooms}) or add a room.</div>
              )}
              {result.metrics[view.strategy].unallocated_count > 0 && (
                <div className="flash warning">{result.metrics[view.strategy].unallocated_count} students could not be seated with {STRATEGY_LABEL[view.strategy]}.
                  Add a room and press Seat students again.</div>
              )}

              <section className="panel hall-panel">
                <div className="hall-head">
                  <div>
                    <h2>{STRATEGY_LABEL[view.strategy]} — {shownRoom.room_no}</h2>
                    <div className="meta">{result.metrics[view.strategy].rule_stepped_down ? 'Alternating pattern (diagonal rule stepped down) · ' : result.diagonal ? 'Diagonals checked · ' : ''}{result.room.label}{result.room.layout && !result.room.aisle_adjacent ? ' (aisles not counted as neighbours)' : ''} · {shownRoom.occupied} of {result.room.capacity} seats used</div>
                  </div>
                  <div className="actions">
                    <label className="sr-only" htmlFor="pick-room">Room</label>
                    <select id="pick-room" value={view.room} onChange={(e) => setView({ ...view, room: Number(e.target.value) })}>
                      {result.rooms.map((r, i) => <option key={r} value={i} disabled={!usedRooms.has(r)}>{r}{usedRooms.has(r) ? '' : ' (empty)'}</option>)}
                    </select>
                    <button type="button" className="btn" onClick={download}>Download CSV</button>
                  </div>
                </div>
                <SeatGrid room={shownRoom} colors={result.colors} seatMin={104} />
                <ul className="legend inline-legend">
                  {Object.entries(result.colors).map(([code, col]) => (
                    <li key={code} style={{ '--bg': col.bg, '--ink-c': col.ink }}><span className="sw" /><span className="code">{code}</span>
                      <span className="cnt num">{shownRoom.seats.filter((s) => s.subject_code === code).length}</span></li>
                  ))}
                </ul>
              </section>

              {user ? (
                <section className="panel">
                  <div className="panel-head"><div><h2>Save as an examination room</h2><p>Adds this layout to the rooms used for real seating plans.</p></div></div>
                  <form className="filters" onSubmit={saveRoom}>
                    <div className="field"><label htmlFor="sv-room">Room number</label>
                      <input id="sv-room" type="text" required value={save.room_no} placeholder="e.g. C-SH4"
                             onChange={(e) => setSave({ ...save, room_no: e.target.value.toUpperCase() })} /></div>
                    <div className="field"><label htmlFor="sv-block">Block</label>
                      <input id="sv-block" type="text" value={save.block} onChange={(e) => setSave({ ...save, block: e.target.value.toUpperCase() })} /></div>
                    <div className="field"><label htmlFor="sv-pr">Priority</label>
                      <input id="sv-pr" type="number" min="1" value={save.priority} onChange={(e) => setSave({ ...save, priority: e.target.value })} /></div>
                    <button className="btn primary" type="submit">Save room</button>
                  </form>
                </section>
              ) : (
                <p className="muted">Examination cell staff can sign in to save this layout as a room.</p>
              )}
            </div>
          )}
        </div>
      </div>
    </>
  )
}
