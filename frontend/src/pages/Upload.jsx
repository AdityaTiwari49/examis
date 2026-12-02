import { useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api.js'
import { ErrorPanel, Loading } from '../components/ui.jsx'
import { useApi, useFlash } from '../context.jsx'
import { thousands } from '../format.js'

const NOTES = {
  students: 'One row per registered student. Semester accepts 3, “Sem 3” or “III”.',
  schedule: 'One row per paper for a branch and semester. Dates are stored as YYYY-MM-DD; shift accepts Morning/Evening or FN/AN.',
  attendance: 'Overall attendance % per roll number (e.g. 82, 82% or 0.82). Updates registered students; rows that also have name, branch and semester register new students.',
  rooms: 'Seat grid of each room; lower priority numbers are filled first. For benches give a layout such as 2-3-2 (cols can then be left blank) and aisle_neighbours yes/no.',
}
const UNITS = { students: 'students', schedule: 'papers', rooms: 'rooms', attendance: 'attendance records' }

function UploadCard({ kind, info, onDone }) {
  const [file, setFile] = useState(null)
  const [busy, setBusy] = useState(false)
  const [drag, setDrag] = useState(false)
  const input = useRef(null)
  const { flash } = useFlash()

  const submit = async (e) => {
    e.preventDefault()
    if (!file) { flash('Choose a CSV or Excel file to upload.', 'error'); return }
    setBusy(true)
    try {
      const res = await api.upload(`/api/upload/${kind}`, file)
      flash(res.summary, 'success')
      res.warnings.forEach((w) => flash(w, 'warning'))
      setFile(null)
      if (input.current) input.current.value = ''
      onDone()
    } catch (err) {
      flash(err.data?.summary || err.message, 'error')
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="panel upload-card">
      <div className="panel-head"><h2>{info.labels[kind]}</h2>
        <a className="btn sm" href={`/api/upload/template/${kind}.csv`}>Template</a></div>
      <div className="panel-body">
        <div className="count-line"><span className="v">{thousands(info.counts[kind])}</span><span className="muted">{UNITS[kind]} stored</span></div>
        <p className="muted" style={{ fontSize: '.88rem' }}>{NOTES[kind]}</p>
        <div>
          <p style={{ fontSize: '.8rem', fontWeight: 600, color: 'var(--ink-soft)', marginBottom: 6 }}>Columns</p>
          <div className="cols">
            {info.required[kind].map((c) => <span key={c} className="col-chip">{c}</span>)}
            {info.optional[kind].map((c) => <span key={c} className="col-chip opt">{c} (optional)</span>)}
          </div>
        </div>
        <form onSubmit={submit}>
          <label className={`drop ${file || drag ? 'has-file' : ''}`}
                 onDragOver={(e) => { e.preventDefault(); setDrag(true) }}
                 onDragLeave={() => setDrag(false)}
                 onDrop={(e) => { e.preventDefault(); setDrag(false); if (e.dataTransfer.files[0]) setFile(e.dataTransfer.files[0]) }}>
            <input ref={input} type="file" accept=".csv,.xlsx,.xlsm" onChange={(e) => setFile(e.target.files[0] || null)} />
            <strong>{file ? file.name : 'Choose a file'}</strong>
            <span>{file ? `${(file.size / 1024).toFixed(1)} KB` : '.csv or .xlsx'}</span>
          </label>
          <button className="btn primary" type="submit" disabled={busy}>{busy ? 'Uploading…' : (kind === 'attendance' ? 'Upload attendance' : `Upload ${UNITS[kind]}`)}</button>
        </form>
      </div>
    </section>
  )
}

export default function Upload() {
  const { data, error, loading, reload } = useApi('/api/upload/info')
  const { flash } = useFlash()
  const navigate = useNavigate()
  const [confirm, setConfirm] = useState(false)
  const [busy, setBusy] = useState('')

  const loadSample = async () => {
    setBusy('sample')
    try {
      const res = await api.post('/api/sample-data')
      flash(res.message, 'success')
      navigate('/')
    } catch (err) { flash(err.message, 'error') } finally { setBusy('') }
  }
  const clearAll = async (e) => {
    e.preventDefault()
    setBusy('clear')
    try {
      const res = await api.post('/api/data/clear', { confirm: true })
      flash(res.message, 'info')
      setConfirm(false)
      reload()
    } catch (err) { flash(err.message, 'error') } finally { setBusy('') }
  }

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Upload data</h1>
          <p>CSV or Excel (.xlsx), up to {data?.max_mb ?? 10} MB. Headers are matched loosely (“Roll No”, “roll_no” and
            “Roll Number” all work). Uploading again updates existing records instead of duplicating them.</p>
        </div>
      </div>
      {loading && !data && <Loading />}
      {error && <ErrorPanel error={error} onRetry={reload} />}
      {data && (
        <>
          <div className="upload-grid">
            {['students', 'attendance', 'schedule', 'rooms'].map((k) => <UploadCard key={k} kind={k} info={data} onDone={reload} />)}
          </div>
          <div className="split">
            <section className="panel">
              <div className="panel-head"><div><h2>Sample dataset</h2><p>Synthetic data shaped like an AKTU college, used in the project report.</p></div></div>
              <div className="panel-body" style={{ display: 'grid', gap: 14 }}>
                <p>1,385 students across CSE, CSE-AIML, IT, ECE, ME and CE (semesters 3, 5, 7), 90 papers from 14 to 18 December
                  2026, and 23 rooms in Blocks A, B and C with 1,368 seats. Loading it updates matching records and keeps
                  anything else you have uploaded.</p>
                <div><button className="btn primary" onClick={loadSample} disabled={!!busy}>
                  {busy === 'sample' ? 'Loading…' : 'Load sample data'}</button></div>
              </div>
            </section>
            <section className="panel">
              <div className="panel-head"><div><h2>Clear all data</h2><p>Start over with an empty database.</p></div></div>
              <div className="panel-body">
                <form onSubmit={clearAll} style={{ display: 'grid', gap: 12 }}>
                  <p className="muted" style={{ fontSize: '.88rem' }}>Deletes all students, schedule entries, rooms, seating plans
                    and run logs. Admin accounts are kept. This cannot be undone.</p>
                  <label className="check"><input type="checkbox" checked={confirm} onChange={(e) => setConfirm(e.target.checked)} />
                    I understand all data will be deleted</label>
                  <div><button className="btn danger" type="submit" disabled={!confirm || !!busy}>
                    {busy === 'clear' ? 'Deleting…' : 'Delete all data'}</button></div>
                </form>
              </div>
            </section>
          </div>
        </>
      )}
    </>
  )
}
