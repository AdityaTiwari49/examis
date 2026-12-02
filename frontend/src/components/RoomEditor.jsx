import { useState } from 'react'
import { api } from '../api.js'
import { useFlash } from '../context.jsx'
import { MiniMap } from './ui.jsx'

const PRESETS = ['2-2-2', '2-3-2', '3-3', '3-2-3', '3-3-3', '2-2-2-2']

/** Split a layout text into widths; returns null when it is not a valid bench pattern. */
export const benchWidths = (text) => {
  const parts = String(text || '').split(/[-,\s]+/).filter(Boolean).map(Number)
  return parts.length > 1 && parts.every((n) => Number.isInteger(n) && n > 0 && n <= 10) ? parts : null
}

/**
 * Create or edit an examination room (single seats or benches with aisles) — the room-design part of
 * the former Room Designer page, now used directly on the generation page. Saves through
 * /api/designer/save-room and calls onSaved(room).
 */
export default function RoomEditor({ room = null, onSaved, onCancel }) {
  const { flash } = useFlash()
  const editing = !!room
  const [roomNo, setRoomNo] = useState(room?.room_no || '')
  const [block, setBlock] = useState(room?.block || '')
  const [priority, setPriority] = useState(room?.priority ?? 1)
  const [rows, setRows] = useState(room?.rows ?? 8)
  const [style, setStyle] = useState(room?.layout ? 'benches' : 'single')
  const [cols, setCols] = useState(room?.cols ?? 6)
  const [layout, setLayout] = useState(room?.layout || '2-3-2')
  const [aisleAdjacent, setAisleAdjacent] = useState(room ? room.aisle_adjacent : false)
  const [busy, setBusy] = useState(false)

  const bench = style === 'benches' ? benchWidths(layout) : null
  const seatCols = bench ? bench.reduce((a, b) => a + b, 0) : Number(cols) || 0
  const layoutText = bench ? bench.join('-') : ''
  const shapeOk = (style === 'single' || !!bench) && rows >= 1 && rows <= 40 && seatCols >= 1 && seatCols <= 40

  const save = async (e) => {
    e.preventDefault()
    setBusy(true)
    try {
      const res = await api.post('/api/designer/save-room', {
        room_no: roomNo, block, priority: Number(priority) || 1, rows: Number(rows), cols: seatCols,
        layout: layoutText, aisle_adjacent: style === 'single' ? true : aisleAdjacent,
      })
      flash(res.message, 'success')
      onSaved?.(res.room)
    } catch (err) {
      flash(err.message, 'error')
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className="panel room-editor" onSubmit={save}>
      <div className="panel-head">
        <div><h2>{editing ? `Edit room ${room.room_no}` : 'Add a room'}</h2>
          <p>{editing ? 'Changes apply to every plan generated from now on.' : 'The new room becomes available for seating straight away.'}</p></div>
        {onCancel && <button type="button" className="btn sm" onClick={onCancel}>Close</button>}
      </div>
      <div className="panel-body form-stack">
        <div className="field-row three">
          <div className="field"><label htmlFor="re-no">Room number</label>
            <input id="re-no" type="text" required value={roomNo} disabled={editing} placeholder="e.g. C-SH4"
                   onChange={(e) => setRoomNo(e.target.value.toUpperCase())} /></div>
          <div className="field"><label htmlFor="re-block">Block</label>
            <input id="re-block" type="text" value={block} onChange={(e) => setBlock(e.target.value.toUpperCase())} /></div>
          <div className="field"><label htmlFor="re-pr">Priority</label>
            <input id="re-pr" type="number" min="1" value={priority} onChange={(e) => setPriority(e.target.value)} /></div>
        </div>
        <div className="field-row">
          <div className="field"><label htmlFor="re-rows">Rows (front to back)</label>
            <input id="re-rows" type="number" min="1" max="40" value={rows} onChange={(e) => setRows(e.target.value)} /></div>
          {style === 'single' && (
            <div className="field"><label htmlFor="re-cols">Seats per row</label>
              <input id="re-cols" type="number" min="1" max="40" value={cols} onChange={(e) => setCols(e.target.value)} /></div>
          )}
        </div>

        <fieldset className="choice">
          <legend>Seating</legend>
          <label className={style === 'single' ? 'on' : ''}>
            <input type="radio" name="re-style" checked={style === 'single'} onChange={() => setStyle('single')} />
            <strong>Single seats</strong><span>One student per desk, desks in a grid</span>
          </label>
          <label className={style === 'benches' ? 'on' : ''}>
            <input type="radio" name="re-style" checked={style === 'benches'} onChange={() => setStyle('benches')} />
            <strong>Benches</strong><span>Two or three students share a bench, aisles between benches</span>
          </label>
        </fieldset>

        {style === 'benches' && (
          <>
            <div className="field">
              <label htmlFor="re-layout">Benches across one row (seats per bench, left to right)</label>
              <input id="re-layout" type="text" value={layout} onChange={(e) => setLayout(e.target.value)}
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

        {shapeOk && (
          <div className="room-preview">
            <MiniMap rows={Number(rows)} cols={seatCols} layout={layoutText} label="Room shape preview" />
            <p><strong>{Number(rows) * seatCols}</strong> seats<br />
              <span className="muted">{rows} rows × {seatCols} seats{bench ? `, benches ${layoutText}` : ''}</span></p>
          </div>
        )}
        <div><button className="btn primary" type="submit" disabled={busy || !shapeOk || !roomNo.trim()}>
          {busy ? 'Saving…' : editing ? 'Save room' : 'Add room'}</button></div>
      </div>
    </form>
  )
}
