/**
 * Door Plan CSV (college format), one block per room, laid out like the hall on screen:
 * FRONT at the top, bench groups as COLUMN 1/2/3 with an empty aisle cell between them,
 * the classes/papers above each seat column, then every seat as "A1, roll number", then the counts.
 * Moved here from the former Room Designer page; works on the plan page's room data.
 */
const esc = (v) => {
  const t = String(v ?? '')
  return /[",\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t
}
const widths = (text, cols) => {
  const parts = String(text || '').split(/[-,\s]+/).filter(Boolean).map(Number)
  return parts.length > 1 && parts.reduce((a, b) => a + b, 0) === cols ? parts : Array.from({ length: cols }, () => 1)
}
const letter = (c) => {
  let s = ''
  let n = c + 1
  while (n) { const r = (n - 1) % 26; s = String.fromCharCode(65 + r) + s; n = Math.floor((n - 1) / 26) }
  return s
}
const roman = (n) => ['', 'I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X'][Number(n)] || String(n)

export function doorPlanCsv(rooms) {
  const lines = []
  const row = (cells) => lines.push(cells.map(esc).join(','))
  rooms.forEach((room) => {
    const groups = []
    let c0 = 0
    widths(room.layout, room.cols).forEach((w) => { groups.push(Array.from({ length: w }, (_, i) => c0 + i)); c0 += w })
    const seats = new Map(room.seats.map((p) => [`${p.row},${p.col}`, p]))
    const width = room.cols * 2 + groups.length - 1
    const perSeatCols = (fn) => {
      const out = []
      groups.forEach((g, gi) => { if (gi) out.push(''); g.forEach((c) => out.push(...fn(c))) })
      return out
    }
    row([`DOOR PLAN (ROOM WISE) - Room ${room.room_no}${room.block ? ` (Block ${room.block})` : ''}`])
    row([`${room.rows} rows x ${room.cols} seats${room.layout ? `, benches ${room.layout}` : ''}`])
    row(['FRONT - INVIGILATOR DESK', ...Array(width - 1).fill('')])
    const colHead = []
    groups.forEach((g, gi) => { if (gi) colHead.push(''); colHead.push(`COLUMN ${gi + 1}`, ...Array(g.length * 2 - 1).fill('')) })
    row(colHead)
    row(perSeatCols((c) => {
      const inCol = room.seats.filter((p) => p.col === c)
      const classes = [...new Set(inCol.map((p) => `${roman(p.semester)}-${p.branch}`))].sort()
      return [classes.length <= 2 ? classes.join(' / ') : 'Mixed classes', '']
    }))
    row(perSeatCols((c) => [[...new Set(room.seats.filter((p) => p.col === c).map((p) => p.subject_code))].sort().join(' / '), '']))
    for (let r = 0; r < room.rows; r++) row(perSeatCols((c) => [`${letter(c)}${r + 1}`, seats.get(`${r},${c}`)?.roll_no || '']))
    row([])
    row(['Class', 'Paper', 'Students'])
    const counts = {}
    room.seats.forEach((p) => {
      const k = `${roman(p.semester)} ${p.branch}|${p.subject_code}`
      counts[k] = (counts[k] || 0) + 1
    })
    Object.keys(counts).sort().forEach((k) => { const [cl, code] = k.split('|'); row([cl, code, counts[k]]) })
    row(['TOTAL', '', room.seats.length])
    row([])
    row([])
  })
  return lines.join('\n')
}
