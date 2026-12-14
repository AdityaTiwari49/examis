import { useMemo } from 'react'
import { YEAR_COLORS, colLetter, roomGeometry, yearOf } from '../format.js'

export default function SeatGrid({ room, colors, hlPaper = null, query = '', seatMin = 114, colorBy = 'paper' }) {
  const seats = useMemo(() => {
    const m = new Map()
    room.seats.forEach((s) => m.set(`${s.row},${s.col}`, s))
    return m
  }, [room])
  const geo = roomGeometry(room.layout, room.cols, `minmax(${seatMin}px, 1fr)`, '22px')
  const q = query.trim().toUpperCase()
  const bandStarts = new Set()
  let bandEnd = 0
  for (const band of (room.row_bands || '').split('-').slice(0, -1)) {
    bandEnd += Number(band)
    bandStarts.add(bandEnd)
  }
  const cells = []
  for (let r = 0; r < room.rows; r++) {
    for (let c = 0; c < room.cols; c++) {
      const s = seats.get(`${r},${c}`)
      const label = `${colLetter(c)}${r + 1}`
      const pos = { gridRow: r + 1, gridColumn: geo.gridCol(c) }
      const benchCls = `${geo.benches ? benchEdge(geo, c, room.cols) : ''}${bandStarts.has(r) ? ' band-start' : ''}`
      if (!s) {
        cells.push(
          <div key={label} className={`seat vacant ${benchCls}`} style={pos} title={`${label} · vacant`}>
            <div className="top"><span>{label}</span></div><div className="roll">vacant</div>
          </div>)
        continue
      }
      const year = s.year || (s.semester ? yearOf(s.semester) : null)
      const col = (colorBy === 'year' && year ? YEAR_COLORS[year] : colors[s.subject_code]) || { bg: '#eee', ink: '#333' }
      const found = q.length >= 3 && s.roll_no.includes(q)
      const hlKey = colorBy === 'year' ? `Y${year}` : s.subject_code
      const cls = ['seat', benchCls, hlPaper === hlKey ? 'hl' : '', found ? 'found' : ''].join(' ').trim()
      cells.push(
        <div key={label} className={cls} style={{ ...pos, '--bg': col.bg, '--ink-c': col.ink }}
             title={[s.label, s.roll_no, s.name, s.branch && `${s.branch} sem ${s.semester}`, `${s.subject_code} ${s.subject_name || ''}`].filter(Boolean).join(' · ')}>
          <div className="top"><span>{s.label || label}{year ? <em className="yr" title={`Year ${year}`}>Y{year}</em> : null}</span><span>{s.subject_code}</span></div>
          <div className="roll">{s.roll_no}</div>
        </div>)
    }
  }
  return (
    <div className="hall-scroll">
      <div className="desk">FRONT — INVIGILATOR DESK</div>
      <div className="grid-wrap">
        <div className="col-heads" style={{ gridTemplateColumns: geo.template }}>
          {Array.from({ length: room.cols }, (_, c) => <span key={c} style={{ gridColumn: geo.gridCol(c) }}>{colLetter(c)}</span>)}
        </div>
        <div className="row-heads" style={{ gridTemplateRows: `repeat(${room.rows}, 64px)` }}>
          {Array.from({ length: room.rows }, (_, r) => <span key={r}>{r + 1}</span>)}
        </div>
        <div className={`seat-grid ${geo.benches ? 'benched' : ''} ${hlPaper ? 'dim' : ''}`}
             style={{ gridTemplateColumns: geo.template, gridTemplateRows: `repeat(${room.rows}, 64px)` }}>
          {cells}
        </div>
      </div>
    </div>
  )
}

/** CSS hooks so seats on one bench read as a single desk. */
function benchEdge(geo, c, cols) {
  const b = geo.benchOf(c)
  const first = c === 0 || geo.benchOf(c - 1) !== b
  const last = c === cols - 1 || geo.benchOf(c + 1) !== b
  return ['on-bench', first ? 'bench-start' : '', last ? 'bench-end' : ''].join(' ').trim()
}

