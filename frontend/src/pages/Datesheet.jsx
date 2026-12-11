import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api.js'
import { Empty, ErrorPanel, Loading } from '../components/ui.jsx'
import { useApi, useFlash } from '../context.jsx'

const FILTERS = [['branch', 'Branch'], ['semester', 'Semester'], ['exam_date', 'Date'], ['shift', 'Shift']]
const SEMESTERS = Array.from({ length: 10 }, (_, index) => index + 1)
const CUSTOM = '__custom__'
const paperOption = ({ subject_code, subject_name }) => JSON.stringify([subject_code, subject_name])
const customPaperOption = ({ branch, semester, subject_code, subject_name }) =>
  ({ field: 'paper', branch, semester, subject_code, subject_name })
const optionKey = (option) => option.field === 'paper'
  ? JSON.stringify(['paper', option.branch, option.semester, option.subject_code, option.subject_name])
  : JSON.stringify([option.field, option.value])

function DraftSelect({ id, label, value, options, onChange, customLabel, placeholder, onRemoveOptions }) {
  const [open, setOpen] = useState(false)
  const [search, setSearch] = useState('')
  const [invalid, setInvalid] = useState(false)
  const [removing, setRemoving] = useState(false)
  const picker = useRef(null)
  const trigger = useRef(null)
  const searchBox = useRef(null)
  const terms = search.trim().toLowerCase().split(/\s+/)
  const matches = options.filter(([, text]) => terms.every((term) => text.toLowerCase().includes(term)))
  const selected = value === CUSTOM ? customLabel : options.find(([key]) => key === String(value))?.[1]
  const showInvalid = invalid && !value

  useEffect(() => {
    if (!open) return
    searchBox.current.focus()
    const closeOutside = (event) => {
      if (!picker.current?.contains(event.target)) setOpen(false)
    }
    document.addEventListener('pointerdown', closeOutside)
    return () => document.removeEventListener('pointerdown', closeOutside)
  }, [open])

  function toggle() {
    setSearch('')
    setOpen(!open)
  }

  function choose(next) {
    onChange(next)
    setInvalid(false)
    setOpen(false)
    trigger.current.focus()
  }

  function handleKeys(event) {
    if (event.key === 'Escape') {
      event.preventDefault()
      setOpen(false)
      trigger.current.focus()
    }
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      if (!open) {
        toggle()
        return
      }
      const buttons = [...picker.current.querySelectorAll('.draft-select-option')]
      const items = [searchBox.current, ...buttons]
      const current = items.indexOf(event.target)
      const step = event.key === 'ArrowDown' ? 1 : -1
      items[(current + step + items.length) % items.length].focus()
    }
  }

  return <>
    <label id={`${id}-label`} htmlFor={id}>{label}</label>
    <div className="draft-select" ref={picker} onKeyDown={handleKeys}
      onBlur={(event) => {
        if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) setOpen(false)
      }}>
      <button id={id} ref={trigger} type="button" className="draft-select-trigger" onClick={toggle}
        aria-expanded={open} aria-controls={open ? `${id}-options` : undefined}
        aria-labelledby={`${id}-label ${id}-value`}
        aria-invalid={showInvalid || undefined} aria-describedby={showInvalid ? `${id}-error` : undefined}>
        <span id={`${id}-value`}>{selected || placeholder || `Select ${label.toLowerCase()}`}</span>
      </button>
      <select className="sr-only" aria-hidden="true" tabIndex={-1} required value={value ? 'selected' : ''}
        onChange={() => {}} onInvalid={(event) => {
          event.preventDefault()
          setInvalid(true)
          if (event.target.form?.querySelector(':is(input, select, textarea):invalid') === event.target) trigger.current.focus()
        }}>
        <option value="">No selection</option>
        <option value="selected">Selected</option>
      </select>
      {open && <div className="draft-select-menu" id={`${id}-options`}>
        <input ref={searchBox} type="search" aria-label={`Search ${label.toLowerCase()} options`}
          placeholder={label === 'Subject paper' ? 'Search by paper code or name' : `Search ${label.toLowerCase()}`}
          value={search} onChange={(event) => setSearch(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter') {
              event.preventDefault()
              if (matches.length === 1) choose(matches[0][0])
            }
          }} />
        <div className="draft-select-list" role="group" aria-label={`${label} options`}>
          {matches.map(([key, text, removable]) => (
            <div className="draft-select-option-row" key={key}>
              <button type="button" className="draft-select-option"
                aria-pressed={key === String(value)} onClick={() => choose(key)}>{text}</button>
              {!!removable?.length && <button type="button" className="draft-select-remove"
                aria-label={`Remove custom option ${text}`} title="Remove custom option" aria-disabled={removing}
                onClick={async () => {
                  if (removing) return
                  setRemoving(true)
                  searchBox.current?.focus()
                  try {
                    await onRemoveOptions(removable)
                  } finally {
                    setRemoving(false)
                  }
                }}>×</button>}
            </div>
          ))}
          {!matches.length && <p className="muted">{search.trim() ? 'No matching options' : 'No options available'}</p>}
          {customLabel && <button type="button" className="draft-select-option"
            aria-pressed={value === CUSTOM} onClick={() => choose(CUSTOM)}>{customLabel}</button>}
          {value && !search.trim() && <button type="button" className="draft-select-option"
            onClick={() => choose('')}>Clear selection</button>}
        </div>
      </div>}
    </div>
    {showInvalid && <small id={`${id}-error`} className="bad">Select {label.toLowerCase()}.</small>}
  </>
}

function DraftChoice({ id, label, value, options, maxLength, onChange, onSave, onRemoveOptions }) {
  const [custom, setCustom] = useState(false)
  const showCustom = custom || (Boolean(value) && !options.some(([key]) => key === value))

  return (
    <div className="field">
      <DraftSelect id={id} label={label} value={showCustom ? CUSTOM : value}
        options={options} customLabel={`Enter a custom ${label.toLowerCase()}`} onRemoveOptions={onRemoveOptions}
        onChange={(next) => {
          setCustom(next === CUSTOM)
          if (next !== CUSTOM) onChange(next)
        }} />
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

function DraftPaper({ paper, index, catalog, branches, shifts, onChange, onRemove, onSave, onRemoveOptions }) {
  const [customPaper, setCustomPaper] = useState(false)
  const id = `draft-${paper.key}`
  const matching = catalog.filter((entry) => (!paper.branch || entry.branch.toLowerCase() === paper.branch.trim().toLowerCase())
    && (!paper.semester || entry.semester === Number(paper.semester)))
  const scheduled = new Set(matching.filter((entry) => entry.scheduled).map((entry) => paperOption(entry).toLowerCase()))
  const grouped = new Map()
  for (const entry of matching) {
    const key = paperOption(entry)
    if (!grouped.has(key)) grouped.set(key, [`${entry.subject_code} · ${entry.subject_name}`, []])
    if (!scheduled.has(key.toLowerCase())) grouped.get(key)[1].push(customPaperOption(entry))
  }
  const options = [...grouped].map(([key, [text, removable]]) => [key, text, removable])
    .sort(([, a], [, b]) => a.localeCompare(b, undefined, { numeric: true }))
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
          maxLength={16} onChange={(shift) => onChange({ shift })} onSave={(value) => onSave({ field: 'shift', value })}
          onRemoveOptions={onRemoveOptions} />
        <DraftChoice id={`${id}-branch`} label="Branch" value={paper.branch} options={branches}
          maxLength={32} onChange={(branch) => onChange({ branch })}
          onSave={(value) => onSave({ field: 'branch', value })} onRemoveOptions={onRemoveOptions} />
        <div className="field">
          <DraftSelect id={`${id}-semester`} label="Semester" value={paper.semester}
            options={SEMESTERS.map((semester) => [String(semester), String(semester)])}
            onChange={(semester) => onChange({ semester })} />
        </div>
        <div className="field datesheet-subject">
          <DraftSelect id={`${id}-paper`} label="Subject paper" value={showCustom ? CUSTOM : hasCurrent ? current : ''}
            placeholder={options.length ? 'Select a paper' : 'No scheduled papers for this class'}
            options={options} onRemoveOptions={onRemoveOptions}
            customLabel="Enter a custom paper"
            onChange={(value) => {
              setCustomPaper(value === CUSTOM)
              if (value === CUSTOM) return
              const [subject_code, subject_name] = value ? JSON.parse(value) : ['', '']
              onChange({ subject_code, subject_name })
            }} />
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
  const [savedCatalog, setSavedCatalog] = useState(null)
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
  const catalog = savedCatalog || data
  const activeOptions = catalog.options || []
  const removed = new Set((catalog.removed_options || []).map(optionKey))
  const draftRows = (draft || []).map((row) => ({
    ...row, branch: row.branch.trim(), shift: row.shift.trim(), semester: Number(row.semester),
    subject_code: row.subject_code.trim(), subject_name: row.subject_name.trim(),
  }))
  const customPapers = [...activeOptions.filter(({ field }) => field === 'paper'),
    ...draftRows.filter((row) => row.branch && row.semester && row.subject_code && row.subject_name).map(customPaperOption)]
  const draftCatalog = [...papers.map((paper) => ({ ...paper, scheduled: true })),
    ...new Map(customPapers.filter((paper) => !removed.has(optionKey(paper))).map((paper) => [optionKey(paper), paper])).values()]
  function draftChoices(field, defaults, customValues) {
    const protectedValues = new Set(defaults.map((value) => value.toLowerCase()))
    return [...new Set([...defaults, ...customValues, ...activeOptions
      .filter((option) => option.field === field).map(({ value }) => value)])].filter(Boolean)
      .filter((value) => protectedValues.has(value.toLowerCase()) || !removed.has(optionKey({ field, value })))
      .map((value) => [value, value, protectedValues.has(value.toLowerCase()) ? [] : [{ field, value }]])
  }
  const draftBranches = draftChoices('branch', papers.map(({ branch }) => branch),
    [...draftCatalog.map(({ branch }) => branch), ...draftRows.map(({ branch }) => branch)])
    .sort(([a], [b]) => a.localeCompare(b))
  const draftShifts = draftChoices('shift', ['Morning', 'Evening', ...papers.map(({ shift }) => shift)],
    draftRows.map(({ shift }) => shift))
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
      setSavedCatalog(response)
      flash('Saved to the datesheet dropdown.', 'success')
      return true
    } catch (problem) {
      flash(problem.message, 'error')
      return false
    }
  }

  async function removeOptions(entries) {
    try {
      const response = await api.post('/api/datesheet/options/remove', { options: entries })
      setSavedCatalog(response)
      flash('Removed custom option from the dropdown.', 'success')
    } catch (problem) {
      flash(problem.message, 'error')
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
        setSavedCatalog(null)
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
          {editing && <div className="panel-head">
            <div><h2>Datesheet draft</h2><p>Saving adds papers and updates matching date, shift, branch and semester entries.</p></div>
            <div className="actions">
              {downloadButtons}
              <button className="btn" type="submit" value="schedule" disabled={!draft.length || saving}>Save to schedule</button>
            </div>
          </div>}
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
            {!draft.length && <Empty>Add a paper to start this datesheet.</Empty>}
            <div className="stack datesheet-draft">
              {draft.map((paper, index) => (
                <DraftPaper key={paper.key} paper={paper} index={index} catalog={draftCatalog} onSave={saveOption}
                  onRemoveOptions={removeOptions}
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
