import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api.js'
import { useFlash } from '../context.jsx'

/** Examination rules: diagonal separation and the attendance cut-off. Saving marks existing plans as outdated. */
export default function RulesPanel({ settings, onSaved }) {
  const { flash } = useFlash()
  const [form, setForm] = useState(settings)
  const [busy, setBusy] = useState(false)
  useEffect(() => setForm(settings), [settings])
  const dirty = JSON.stringify(form) !== JSON.stringify(settings)

  const save = async (e) => {
    e.preventDefault()
    setBusy(true)
    try {
      const res = await api.post('/api/settings', { ...form, attendance_cutoff: Number(form.attendance_cutoff) })
      flash('Exam rules saved. Generate plans again to apply them.', 'success')
      onSaved?.(res)
    } catch (err) {
      flash(err.message, 'error')
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="panel">
      <div className="panel-head"><div><h2>Exam rules</h2><p>Applied every time a plan is generated.</p></div></div>
      <form className="panel-body rules" onSubmit={save}>
        <label className="rule">
          <input type="checkbox" checked={form.diagonal_rule} onChange={(e) => setForm({ ...form, diagonal_rule: e.target.checked })} />
          <span><strong>Keep same-paper students apart diagonally</strong>
            <small>Besides side by side and front–back, no two students of one paper sit at a diagonal. Needs at least four papers
              per room; CAGI opens extra rooms when a paper is too large.</small></span>
        </label>
        <label className="rule">
          <input type="checkbox" checked={form.attendance_rule} onChange={(e) => setForm({ ...form, attendance_rule: e.target.checked })} />
          <span><strong>Seat only students who meet the attendance requirement</strong>
            <small>Students below the cut-off are left out of every plan and listed on the <Link to="/eligibility">Eligibility</Link> page.
              Students without an uploaded attendance figure are treated as eligible.</small></span>
        </label>
        <div className="rule-cutoff">
          <label htmlFor="cutoff">Minimum attendance</label>
          <div className="with-unit">
            <input id="cutoff" type="number" min="0" max="100" step="0.5" value={form.attendance_cutoff}
                   disabled={!form.attendance_rule} onChange={(e) => setForm({ ...form, attendance_cutoff: e.target.value })} />
            <span>%</span>
          </div>
          <small className="muted">Eligible when attendance is at least this value.</small>
        </div>
        <div><button className="btn primary" type="submit" disabled={!dirty || busy}>{busy ? 'Saving…' : 'Save rules'}</button></div>
      </form>
    </section>
  )
}
