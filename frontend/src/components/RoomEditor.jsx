import { useState } from 'react'
import { api } from '../api.js'
import { useFlash } from '../context.jsx'
import { layoutLabel } from '../format.js'
import { MiniMap } from './ui.jsx'

const PRESETS = ['2-2-2', '2-3-2', '3-3', '3-2-3', '3-3-3', '2-2-2-2']
const LAST_EDITED_LAYOUT = 'examez.last-edited-room-layout'

function loadLastEditedLayout() {
  try {
    const saved = JSON.parse(localStorage.getItem(LAST_EDITED_LAYOUT))
    if (saved && Number.isInteger(saved.rows) && Number.isInteger(saved.cols)
      && typeof saved.layout === 'string' && typeof saved.aisle_adjacent === 'boolean') return saved
  } catch {
    // Room editing is still available when browser storage is unavailable.
  }
  return null
}

/** Split a layout text into widths; returns null when it is not a valid bench pattern. */
export const benchWidths = (text) => {
  const parts = String(text || '').split(/[-,\s]+/).filter(Boolean).map(Number)
  return parts.length > 1 && parts.every((n) => Number.isInteger(n) && n > 0 && n <= 10) ? parts : null
}

/**
 * Create or edit one room, or apply a shared layout to existing rooms.
 */
export default function RoomEditor({ room = null, groupRooms = null, addMany = false, onSaved, onCancel }) {
  const { flash } = useFlash()
  const editing = !!room
  const bulk = groupRooms !== null
  const [savedLayout] = useState(() => editing || bulk ? loadLastEditedLayout() : null)
  const initialLayout = savedLayout ?? room
  const [roomNo, setRoomNo] = useState(room?.room_no || '')
  const [block, setBlock] = useState(room?.block || '')
  const [priority, setPriority] = useState(room?.priority ?? 1)
  const [rows, setRows] = useState(room?.rows ?? 8)
  const [rowBands, setRowBands] = useState(room?.row_bands || '')
  const [style, setStyle] = useState(room?.layout ? 'benches' : 'single')
  const [cols, setCols] = useState(room?.cols ?? 6)
  const [layout, setLayout] = useState(room?.layout || '2-3-2')
  const [aisleAdjacent, setAisleAdjacent] = useState(room ? room.aisle_adjacent : false)
  const [busy, setBusy] = useState(false)
  const [targets, setTargets] = useState(new Set())
  const layoutGroups = new Map()
  for (const entry of groupRooms || []) {
    const key = JSON.stringify([entry.rows, entry.cols, entry.layout || '', entry.row_bands || '', !!entry.layout && entry.aisle_adjacent])
    if (!layoutGroups.has(key)) layoutGroups.set(key, [])
    layoutGroups.get(key).push(entry)
  }

  const bench = style === 'benches' ? benchWidths(layout) : null
  const seatCols = bench ? bench.reduce((a, b) => a + b, 0) : Number(cols) || 0
  const layoutText = bench ? bench.join('-') : ''
  const validBands = !rowBands.trim() || (/^\d+(-\d+)*$/.test(rowBands.trim())
    && rowBands.split('-').every((part) => Number(part) > 0)
    && rowBands.split('-').reduce((sum, part) => sum + Number(part), 0) === Number(rows))
  const shapeOk = (style === 'single' || !!bench) && Number.isInteger(Number(rows)) && Number.isInteger(seatCols)
    && rows >= 1 && rows <= 40 && seatCols >= 1 && seatCols <= 40 && layoutText.length <= 64 && validBands
  const targetCount = groupRooms?.filter((entry) => targets.has(entry.room_no)).length ?? 0
  const newNumbers = addMany ? roomNo.split(/[,\n]+/).map((value) => value.trim()).filter(Boolean) : [roomNo.trim()]

  function selectLayoutGroup(key) {
    const entries = layoutGroups.get(key)
    if (!entries) return
    setTargets(new Set(entries.map((entry) => entry.room_no)))
    fillLayout(entries[0])
  }

  function fillLayout(sample) {
    setRows(sample.rows)
    setRowBands(sample.row_bands || '')
    setCols(sample.cols)
    setStyle(sample.layout ? 'benches' : 'single')
    setLayout(sample.layout || '2-3-2')
    setAisleAdjacent(sample.aisle_adjacent)
  }

  const save = async (e) => {
    e.preventDefault()
    setBusy(true)
    try {
      const shape = {
        rows: Number(rows), cols: seatCols,
        layout: layoutText, row_bands: rowBands.trim(), aisle_adjacent: style === 'single' ? true : aisleAdjacent,
      }
      let res
      if (bulk) {
        res = await api.post('/api/designer/apply-layout', {
          ...shape, room_nos: groupRooms.filter((entry) => targets.has(entry.room_no)).map((entry) => entry.room_no),
        })
      } else if (editing) {
        res = await api.post('/api/designer/save-room', { ...shape, room_no: roomNo, block, priority: Number(priority) || 1 })
      } else {
        res = await api.post('/api/designer/create-rooms', { ...shape, room_nos: newNumbers, block, priority: Number(priority) || 1 })
      }
      if (editing || bulk) {
        try {
          localStorage.setItem(LAST_EDITED_LAYOUT, JSON.stringify(shape))
        } catch {
          // Storage failure does not change the result of the room save.
        }
      }
      flash(res.message, 'success')
      onSaved?.(res.room_nos || [])
    } catch (err) {
      flash(err.message, 'error')
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className="panel room-editor" onSubmit={save}>
      <div className="panel-head">
        <div><h2>{bulk ? 'Edit multiple rooms' : editing ? `Edit room ${room.room_no}` : addMany ? 'Add multiple rooms' : 'Add one room'}</h2>
          <p>{bulk ? 'Choose the rooms that should share one layout. Changes apply to future seating plans.'
            : editing ? 'Changes apply to every plan generated from now on.'
            : addMany ? 'All new rooms will share the layout, block, and priority below.' : 'The new room becomes available for seating straight away.'}</p></div>
        {onCancel && <button type="button" className="btn sm" disabled={busy} onClick={onCancel}>Close</button>}
      </div>
      <div className="panel-body form-stack">
        {bulk ? <>
          <div className="field">
            <label htmlFor="re-group">Select rooms by current layout</label>
            <select id="re-group" value="" onChange={(event) => selectLayoutGroup(event.target.value)}>
              <option value="">Choose a group or pick rooms below</option>
              {[...layoutGroups].map(([key, entries]) => {
                const sample = entries[0]
                const aisle = sample.layout ? (sample.aisle_adjacent ? ' · adjacent across aisles' : ' · aisles separate seats') : ''
                return <option key={key} value={key}>
                  {sample.rows} × {sample.cols} · {layoutLabel(sample.layout, sample.cols)}{aisle} · {entries.length} {entries.length === 1 ? 'room' : 'rooms'}
                  {sample.row_bands ? ` · row bands ${sample.row_bands}` : ''}
                </option>
              })}
            </select>
          </div>
          <fieldset className="bulk-room-targets">
            <legend>Rooms to format ({targetCount} selected)</legend>
            <label className="check bulk-room-select-all">
              <input
                type="checkbox"
                checked={groupRooms.length > 0 && targetCount === groupRooms.length}
                disabled={groupRooms.length === 0}
                ref={(input) => {
                  if (input) input.indeterminate = targetCount > 0 && targetCount < groupRooms.length
                }}
                onChange={(event) => setTargets(new Set(event.target.checked ? groupRooms.map((entry) => entry.room_no) : []))}
              />
              Select all rooms
            </label>
            <div className="bulk-room-list">
              {groupRooms.map((entry) => <label className="check" key={entry.room_no}>
                <input type="checkbox" checked={targets.has(entry.room_no)} onChange={(event) => {
                  const checked = event.target.checked
                  setTargets((previous) => {
                    const next = new Set(previous)
                    if (checked) next.add(entry.room_no)
                    else next.delete(entry.room_no)
                    return next
                  })
                }} />
                {entry.room_no}
              </label>)}
            </div>
          </fieldset>
        </> : <div className="field-row three">
          <div className="field"><label htmlFor="re-no">{addMany ? 'Room numbers' : 'Room number'}</label>
            {addMany
              ? <textarea id="re-no" rows={3} required value={roomNo} placeholder="A-105, A-106, A-107"
                  aria-describedby="re-no-help" onChange={(e) => setRoomNo(e.target.value.toUpperCase())} />
              : <input id="re-no" type="text" required value={roomNo} disabled={editing} placeholder="e.g. C-SH4" maxLength={32}
                  onChange={(e) => setRoomNo(e.target.value.toUpperCase())} />}
            {addMany && <small className="muted" id="re-no-help">Separate room numbers with commas or new lines.</small>}
          </div>
          <div className="field"><label htmlFor="re-block">Block</label>
            <input id="re-block" type="text" maxLength={16} value={block} onChange={(e) => setBlock(e.target.value.toUpperCase())} /></div>
          <div className="field"><label htmlFor="re-pr">Priority</label>
            <input id="re-pr" type="number" min="1" value={priority} onChange={(e) => setPriority(e.target.value)} /></div>
        </div>}
        {savedLayout && (
          <div className="actions">
            <small className="muted">The layout fields start with your last saved edit.</small>
            {editing && <button type="button" className="btn sm" disabled={busy} onClick={() => fillLayout(room)}>
              Use this room’s current layout
            </button>}
          </div>
        )}
        <div className="field-row">
          <div className="field"><label htmlFor="re-rows">Rows (front to back)</label>
            <input id="re-rows" type="number" min="1" max="40" value={rows} onChange={(e) => setRows(e.target.value)} /></div>
          {style === 'single' && (
            <div className="field"><label htmlFor="re-cols">Seats per row</label>
              <input id="re-cols" type="number" min="1" max="40" value={cols} onChange={(e) => setCols(e.target.value)} /></div>
          )}
        </div>
        <div className="field">
          <label htmlFor="re-row-bands">Row bands (optional)</label>
          <input id="re-row-bands" type="text" value={rowBands} maxLength={80} aria-invalid={!validBands}
            placeholder="2-3-2 for 7 rows" onChange={(event) => setRowBands(event.target.value)} />
          <small className={validBands ? 'muted' : 'bad'}>
            {validBands ? 'Between bands, only straight front-to-back neighbours are connected.' : 'Use positive counts separated by dashes that add up to the room’s rows.'}
          </small>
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
              {layoutText.length > 64 && <small className="bad">The bench layout must fit in 64 characters.</small>}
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
        <div><button className="btn primary" type="submit" disabled={busy || !shapeOk || (bulk ? !targetCount : !newNumbers[0])}>
          {busy ? 'Saving…' : bulk ? 'Apply layout' : editing ? 'Save room' : addMany ? 'Add rooms' : 'Add room'}</button></div>
      </div>
    </form>
  )
}
