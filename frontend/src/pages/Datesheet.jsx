import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api.js'
import { Empty, ErrorPanel, Loading } from '../components/ui.jsx'
import { useApi, useFlash } from '../context.jsx'

const FILTERS = [['branch', 'Branch'], ['semester', 'Semester'], ['exam_date', 'Date'], ['shift', 'Shift']]
const SEMESTERS = Array.from({ length: 10 }, (_, index) => index + 1)
const CUSTOM = '__custom__'
const paperOption = ({ subject_code, subject_name }) => JSON.stringify([subject_code, subject_name])

function DraftChoice({ id, label, value, options, maxLength, onChange, onSave }) {
  const [custom, setCustom] = useState(false)
  const showCustom = custom || (Boolean(value) && !options.includes(value))

  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <select id={id} value={showCustom ? CUSTOM : value} required
        onChange={(event) => {
          const next = event.target.value
          setCustom(next === CUSTOM)
          if (next !== CUSTOM) onChange(next)
        }}>
        <option value="">Select {label.toLowerCase()}</option>
        {options.map((option) => <option key={option}>{option}</option>)}
        <option value={CUSTOM}>Enter a custom {label.toLowerCase()}</option>
      </select>
      {showCustom && <>
        <input type="text" aria-label={`Custom ${label.toLowerCase()}`} value={value}
          maxLength={maxLength} required onChange={(event) => onChange(event.target.value)} />
        <button type="button" className="btn sm" disabled={!value.trim()} onClick={async () => {
          if (await onSave(value.trim())) {
            onChange(value.trim())
            setCustom(false)
          }
        }}>Save {label.toLowerCase()} to dropdown</button>
      </>}
    </div>
  )
}

function DraftPaper({ paper, index, catalog, branches, shifts, onChange, onRemove, onSave }) {
  const [customPaper, setCustomPaper] = useState(false)
  const id = `draft-${paper.key}`
  const matching = catalog.filter((entry) => (!paper.branch || entry.branch === paper.branch)
    && (!paper.semester || entry.semester === Number(paper.semester)))
  const options = [...new Map(matching.map((entry) => [paperOption(entry), entry]))]
    .sort(([, a], [, b]) => a.subject_code.localeCompare(b.subject_code, undefined, { numeric: true })
      || a.subject_name.localeCompare(b.subject_name))
  const current = paperOption(paper)
  const hasCurrent = Boolean(paper.subject_code || paper.subject_name)
  const showCustom = customPaper || (hasCurrent && !options.some(([value]) => value === current))

  return (
    <fieldset className="datesheet-paper">
      <legend>Paper {index + 1}</legend>
      <div className="datesheet-paper-fields">
        <div className="field">
          <label htmlFor={`${id}-date`}>Date</label>
          <input id={`${id}-date`} type="date" value={paper.exam_date} required
            onChange={(event) => onChange({ exam_date: event.target.value })} />
        </div>
        <DraftChoice id={`${id}-shift`} label="Shift" value={paper.shift} options={shifts}
          maxLength={16} onChange={(shift) => onChange({ shift })} onSave={(value) => onSave({ field: 'shift', value })} />
        <DraftChoice id={`${id}-branch`} label="Branch" value={paper.branch} options={branches}
          maxLength={32} onChange={(branch) => onChange({ branch })}
          onSave={(value) => onSave({ field: 'branch', value })} />
        <div className="field">
          <label htmlFor={`${id}-semester`}>Semester</label>
          <select id={`${id}-semester`} value={paper.semester} required
            onChange={(event) => onChange({ semester: event.target.value })}>
            <option value="">Select semester</option>
            {SEMESTERS.map((semester) => <option key={semester} value={semester}>{semester}</option>)}
          </select>
        </div>
        <div className="field datesheet-subject">
          <label htmlFor={`${id}-paper`}>Subject paper</label>
          <select id={`${id}-paper`} value={showCustom ? CUSTOM : hasCurrent ? current : ''} required
            onChange={(event) => {
              const value = event.target.value
              setCustomPaper(value === CUSTOM)
              if (value === CUSTOM) return
              const [subject_code, subject_name] = value ? JSON.parse(value) : ['', '']
              onChange({ subject_code, subject_name })
            }}>
            <option value="">{options.length ? 'Select a paper' : 'No scheduled papers for this class'}</option>
            {options.map(([value, entry]) => <option key={value} value={value}>{entry.subject_code} · {entry.subject_name}</option>)}
            <option value={CUSTOM}>Enter a custom paper</option>
          </select>
        </div>
        {showCustom && <>
          <div className="field">
            <label htmlFor={`${id}-code`}>Paper code</label>
            <input id={`${id}-code`} type="text" value={paper.subject_code} required maxLength={32}
              onChange={(event) => onChange({ subject_code: event.target.value })} />
          </div>
          <button type="button" className="btn"
            disabled={!paper.branch.trim() || !paper.semester || !paper.subject_code.trim() || !paper.subject_name.trim()}
            onClick={async () => {
              const entry = { branch: paper.branch.trim(), semester: Number(paper.semester),
                subject_code: paper.subject_code.trim(), subject_name: paper.subject_name.trim() }
              if (await onSave({ field: 'paper', ...entry })) {
                onChange(entry)
                setCustomPaper(false)
              }
            }}>Save paper to dropdown</button>
          <div className="field">
            <label htmlFor={`${id}-name`}>Subject name</label>
            <input id={`${id}-name`} type="text" value={paper.subject_name} required maxLength={160}
              onChange={(event) => onChange({ subject_name: event.target.value })} />
          </div>
        </>}
        <button type="button" className="btn danger" aria-label={`Remove paper ${index + 1}`} onClick={onRemove}>Remove</button>
      </div>
    </fieldset>
  )
}

export default function Datesheet() {
  const { data, error, loading, reload } = useApi('/api/datesheet')
  const { flash } = useFlash()
  const [savedOptions, setSavedOptions] = useState(null)
  const [examType, setExamType] = useState('')
  const [filters, setFilters] = useState({})
  const [selected, setSelected] = useState(new Set())
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState(null)
  const [timings, setTimings] = useState({})
  const [saving, setSaving] = useState(false)
  const [exportError, setExportError] = useState(null)

  if (error) return <ErrorPanel error={error} onRetry={reload} />
  if (loading && !data) return <Loading />

  const papers = data.papers
  const options = savedOptions || data.options || []
  const draftRows = (draft || []).map((row) => ({
    ...row, branch: row.branch.trim(), shift: row.shift.trim(), semester: Number(row.semester),
    subject_code: row.subject_code.trim(), subject_name: row.subject_name.trim(),
  }))
  const draftCatalog = [...papers, ...options.filter(({ field }) => field === 'paper'),
    ...draftRows.filter((row) => row.branch && row.semester && row.subject_code && row.subject_name)]
  const draftBranches = [...new Set([...draftCatalog.map(({ branch }) => branch),
    ...draftRows.map(({ branch }) => branch).filter(Boolean),
    ...options.filter(({ field }) => field === 'branch').map(({ value }) => value)])].sort()
  const draftShifts = [...new Set(['Morning', 'Evening', ...papers.map(({ shift }) => shift),
    ...draftRows.map(({ shift }) => shift).filter(Boolean),
    ...options.filter(({ field }) => field === 'shift').map(({ value }) => value)])]
  const visible = papers.filter((paper) => FILTERS.every(([key]) =>
    !filters[key]?.length || filters[key].includes(String(paper[key]))))
  const chosen = papers.filter((paper) => selected.has(paper.id))
  const activeRows = editing ? draft : chosen
  const shifts = [...new Set(activeRows.map((paper) => paper.shift.trim()).filter(Boolean))]
  const allVisibleSelected = visible.length > 0 && visible.every((paper) => selected.has(paper.id))
  const hiddenSelected = chosen.length - visible.filter((paper) => selected.has(paper.id)).length
  const papersToAdd = chosen.filter(({ id }) => !draft?.some((row) => row.id === id))

  function toggleFilter(key, value) {
    setFilters((previous) => {
      const values = previous[key] || []
      return { ...previous, [key]: values.includes(value) ? values.filter((item) => item !== value) : [...values, value] }
    })
  }

  function blankPaper() {
    return { key: crypto.randomUUID(), exam_date: '', shift: 'Morning', branch: '',
      semester: '', subject_code: '', subject_name: '' }
  }

  function openEditor() {
    if (!draft) {
      setDraft(chosen.length ? chosen.map((paper) => ({ ...paper, key: paper.id })) : [blankPaper()])
    }
    setExportError(null)
    setEditing(true)
  }

  function editPaper(key, changes) {
    setDraft((rows) => rows.map((row) => row.key === key ? { ...row, ...changes } : row))
  }

  async function saveOption(option) {
    try {
      const response = await api.post('/api/datesheet/options', option)
      setSavedOptions(response.options)
      flash('Saved to the datesheet dropdown.', 'success')
      return true
    } catch (problem) {
      flash(problem.message, 'error')
      return false
    }
  }

  function selectPapers(rows, checked) {
    setSelected((previous) => {
      const next = new Set(previous)
      for (const { id } of rows) {
        if (checked) next.add(id)
        else next.delete(id)
      }
      return next
    })
  }

  async function submitDraft(event) {
    event.preventDefault()
    const format = event.nativeEvent.submitter?.value || 'pdf'
    setSaving(true)
    setExportError(null)
    try {
      const selection = editing
        ? { rows: draft.map(({ key, id, ...row }) => ({ ...row, semester: Number(row.semester) })) }
        : { ids: chosen.map(({ id }) => id) }
      if (format === 'schedule') {
        const result = await api.post('/api/datesheet/schedule', selection)
        flash(`${result.summary} Open Sessions to generate seating plans.`, 'success')
        reload()
        return
      }
      const file = await api.download(`/api/datesheet/${format}`, { exam_type: examType, ...selection, timings })
      const url = URL.createObjectURL(file)
      const link = document.createElement('a')
      link.href = url
      link.download = `CEMAS_${examType.replaceAll(' ', '-')}_Datesheet.${format}`
      link.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
      if (editing) {
        setSavedOptions(null)
        reload()
      }
    } catch (problem) {
      if (format === 'schedule') flash(problem.message, 'error')
      else setExportError(problem)
    } finally {
      setSaving(false)
    }
  }

  const downloadButtons = (
    <>
      <button className="btn primary" type="submit" value="pdf" disabled={!examType || !activeRows.length || saving}>
        Download PDF
      </button>
      <button className="btn" type="submit" value="xlsx" disabled={!examType || !activeRows.length || saving}>
        Download Excel
      </button>
    </>
  )

  return (
    <>
      <div className="page-head">
        <div><h1>Datesheet</h1><p>Select scheduled papers and download a college-format datesheet.</p></div>
        <div className="actions">
          <Link className="btn" to="/upload">Upload schedule</Link>
          {editing
            ? <button type="button" className="btn" onClick={() => { setEditing(false); setExportError(null) }}>Back to paper selection</button>
            : <button type="button" className="btn" onClick={openEditor}>{draft ? 'Resume manual draft' : 'Edit datesheet manually'}</button>}
        </div>
      </div>
      <form className="panel" onSubmit={submitDraft}>
          <div className="filters">
            <div className="field"><label htmlFor="datesheet-type">Exam type</label>
              <select id="datesheet-type" value={examType} onChange={(event) => setExamType(event.target.value)}>
                <option value="">Select exam type</option>
                {data.exam_types.map((type) => <option key={type}>{type}</option>)}
              </select>
            </div>
            {shifts.map((shift) => <div className="field" key={shift}>
              <label htmlFor={`datesheet-time-${shift}`}>{shift} time (optional)</label>
              <input id={`datesheet-time-${shift}`} type="text" maxLength={48} placeholder="09:30 AM – 11:30 AM"
                value={timings[shift] || ''} onChange={(event) => setTimings({ ...timings, [shift]: event.target.value })} />
            </div>)}
          </div>
          {editing ? <>
            <div className="panel-head">
              <div><h2>Datesheet draft</h2><p>Saving adds papers and updates matching date, shift, branch and semester entries.</p></div>
              <div className="actions">
                {downloadButtons}
                <button className="btn" type="submit" value="schedule" disabled={!draft.length || saving}>Save to schedule</button>
              </div>
            </div>
            {!draft.length && <Empty>Add a paper to start this datesheet.</Empty>}
            <div className="stack datesheet-draft">
              {draft.map((paper, index) => (
                <DraftPaper key={paper.key} paper={paper} index={index} catalog={draftCatalog} onSave={saveOption}
                  branches={draftBranches} shifts={draftShifts} onChange={(changes) => editPaper(paper.key, changes)}
                  onRemove={() => setDraft((rows) => rows.filter(({ key }) => key !== paper.key))} />
              ))}
            </div>
            {papersToAdd.length > 0 && <div className="filters">
              <button type="button" className="btn" onClick={() => setDraft((rows) => [
                ...rows, ...papersToAdd.map((paper) => ({ ...paper, key: paper.id })),
              ])}>Add selected papers to draft</button>
            </div>}
          </> : !papers.length ? <Empty title="No scheduled papers">Upload a schedule or edit the datesheet manually.</Empty> : <>
          <div className="filters datesheet-filters">
            {FILTERS.map(([key, label]) => <div className="field" key={key}>
              {key === 'branch' || key === 'semester' ? (
                <><span className="datesheet-filter-label" id={`filter-label-${key}`}>{label}</span>
                <details className="datesheet-picker" name="datesheet-picker">
                  <summary aria-labelledby={`filter-label-${key} filter-value-${key}`}>
                    <span id={`filter-value-${key}`}>{filters[key]?.length ? `${filters[key].length} selected` : `All ${key === 'branch' ? 'branches' : 'semesters'}`}</span>
                  </summary>
                  <fieldset className="datesheet-options" aria-labelledby={`filter-label-${key}`}>
                  {[...new Set(papers.map((paper) => String(paper[key])))]
                    .sort((a, b) => a.localeCompare(b, undefined, { numeric: true })).map((value) => (
                    <label key={value}>
                      <input type="checkbox" checked={filters[key]?.includes(value) ?? false}
                        onChange={() => toggleFilter(key, value)} /> {value}
                    </label>
                  ))}
                  </fieldset>
                </details></>
              ) : <>
                <label htmlFor={`datesheet-${key}`}>{label}</label>
                <select id={`datesheet-${key}`} value={filters[key]?.[0] || ''}
                  onChange={(event) => setFilters({ ...filters, [key]: event.target.value ? [event.target.value] : [] })}>
                <option value="">All</option>
                {[...new Set(papers.map((paper) => paper[key]))].sort().map((value) => <option key={value}>{value}</option>)}
                </select>
              </>}
            </div>)}
            <button type="button" className="btn datesheet-reset" disabled={!Object.values(filters).some((values) => values.length)}
              onClick={() => setFilters({})}>Clear filters</button>
          </div>
          <div className="table-wrap">
            <table className="data datesheet-schedule">
              <thead><tr><th><input type="checkbox" aria-label="Select all visible papers" disabled={!visible.length}
                checked={allVisibleSelected} onChange={(event) => selectPapers(visible, event.target.checked)} /></th>
                <th>Date</th><th>Shift</th><th>Branch</th><th>Semester</th><th>Code</th><th>Subject</th></tr></thead>
              <tbody>{visible.map((paper) => <tr key={paper.id}>
                <td><input type="checkbox" aria-label={`Select ${paper.subject_code} for ${paper.branch} semester ${paper.semester} on ${paper.exam_date} ${paper.shift}`}
                  checked={selected.has(paper.id)} onChange={(event) => selectPapers([paper], event.target.checked)} /></td>
                <td>{paper.exam_date}</td><td>{paper.shift}</td><td>{paper.branch}</td><td>{paper.semester}</td>
                <td>{paper.subject_code}</td><td>{paper.subject_name}</td>
              </tr>)}</tbody>
            </table>
          </div>
          {!visible.length && <Empty>No papers match the filters.</Empty>}
          </>}
          {exportError && <ErrorPanel error={exportError} />}
          <div className="pager">
            <span aria-live="polite">{editing ? `${draft.length} draft rows` :
              `${chosen.length} selected${hiddenSelected ? ` (${hiddenSelected} outside filters)` : ''}`}</span>
            <div className="actions">
              {editing
                ? <button type="button" className="btn" onClick={() => setDraft((rows) => [...rows, blankPaper()])}>Add paper</button>
                : <>
                  <button type="button" className="btn" disabled={!selected.size}
                    onClick={() => setSelected(new Set())}>Clear selection</button>
                  {downloadButtons}
                </>}
            </div>
          </div>
        </form>
    </>
  )
}
