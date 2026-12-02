export const thousands = (n) => (n ?? 0).toLocaleString('en-IN')
export const pct = (n) => `${Number(n ?? 0).toFixed(2)}%`
export const ms = (n) => `${Number(n ?? 0).toFixed(2)} ms`

const parse = (iso) => {
  const [y, m, d] = String(iso).split('-').map(Number)
  return new Date(y, (m || 1) - 1, d || 1)
}
export const weekday = (iso) => parse(iso).toLocaleDateString('en-GB', { weekday: 'long' })
export const shortDate = (iso) => parse(iso).toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' })
export const prettyDate = (iso) => `${shortDate(iso)} (${weekday(iso)})`

export const colLetter = (col) => {
  let s = ''
  let n = col + 1
  while (n) { const r = (n - 1) % 26; s = String.fromCharCode(65 + r) + s; n = Math.floor((n - 1) / 26) }
  return s
}
export const seatLabel = (row, col) => `${colLetter(col)}${row + 1}`

export const STATUS_LABEL = {
  allocated: 'Allocated', pending: 'Not generated', outdated: 'Data changed', incomplete: 'Incomplete',
  partial: 'Partly seated',
}

/** Bench layout helpers. layout "2-3-2" -> benches [2,3,2]; "" -> one bench per seat (plain grid). */
export function parseLayout(layout, cols) {
  const parts = String(layout || '').split(/[-,\s]+/).map(Number).filter((n) => n > 0)
  if (parts.length > 1 && parts.reduce((a, b) => a + b, 0) === cols) return parts
  return null
}

/**
 * CSS-grid geometry for a room: seat tracks with an aisle track between benches.
 * Returns { template, gridCol(c), benches } where gridCol is the 1-based CSS column for seat column c.
 */
export function roomGeometry(layout, cols, seatTrack, aisleTrack = '18px') {
  const benches = parseLayout(layout, cols)
  if (!benches) {
    return { benches: null, template: `repeat(${cols}, ${seatTrack})`, gridCol: (c) => c + 1, benchOf: () => 0 }
  }
  const tracks = []
  const map = []
  const benchOf = []
  benches.forEach((w, b) => {
    if (b > 0) tracks.push(aisleTrack)
    for (let i = 0; i < w; i++) { tracks.push(seatTrack); map.push(tracks.length); benchOf.push(b) }
  })
  return { benches, template: tracks.join(' '), gridCol: (c) => map[c], benchOf: (c) => benchOf[c] }
}

export const layoutLabel = (layout, cols) => {
  const b = parseLayout(layout, cols)
  return b ? `benches ${b.join('-')}` : 'single seats'
}

export const yearOf = (semester) => Math.floor((Number(semester) + 1) / 2)
export const yearLabel = (semester) => {
  const y = yearOf(semester)
  return ({ 1: '1st year', 2: '2nd year', 3: '3rd year' })[y] || `${y}th year`
}
/** Fixed colours per year so invigilators learn them (1st–5th year). */
export const YEAR_COLORS = {
  1: { bg: '#E3F1E6', ink: '#2D7A4E' }, 2: { bg: '#DCE8FB', ink: '#2F5DA8' },
  3: { bg: '#FFF1C9', ink: '#9A7400' }, 4: { bg: '#F3E1F7', ink: '#8A3FA0' }, 5: { bg: '#FBE3D6', ink: '#B5532A' },
}
