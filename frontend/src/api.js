// Thin fetch wrapper for the Flask API. Cookies carry the session; every
// state-changing request sends the CSRF token in the X-CSRF-Token header.

let csrfToken = null
export const setCsrf = (t) => { csrfToken = t }

export class ApiError extends Error {
  constructor(message, status, data) {
    super(message)
    this.status = status
    this.data = data
  }
}

let onUnauthorized = () => {}
export const setUnauthorizedHandler = (fn) => { onUnauthorized = fn }

async function request(method, url, { json, form, signal, download = false } = {}) {
  const headers = { Accept: download ? '*/*' : 'application/json' }
  let body
  if (json !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(json)
  } else if (form) {
    body = form
  }
  if (method !== 'GET' && csrfToken) headers['X-CSRF-Token'] = csrfToken

  let res
  try {
    res = await fetch(url, { method, headers, body, credentials: 'same-origin', signal })
  } catch (err) {
    if (err.name === 'AbortError') throw err
    throw new ApiError('Cannot reach the ExamEZ server. Check that the backend is running on port 5000.', 0)
  }
  const isJson = (res.headers.get('content-type') || '').includes('application/json')
  const data = isJson ? await res.json() : null
  if (res.status === 401 && !url.endsWith('/auth/login')) onUnauthorized()
  if (!res.ok) {
    throw new ApiError((data && (data.error || data.summary)) || `Request failed (${res.status})`, res.status, data)
  }
  return download ? res.blob() : data
}

export const api = {
  get: (url, opts) => request('GET', url, opts),
  post: (url, json, opts) => request('POST', url, { ...opts, json: json ?? {} }),
  download: (url, json) => request('POST', url, { json, download: true }),
  upload: (url, file) => {
    const form = new FormData()
    form.append('file', file)
    return request('POST', url, { form })
  },
}

export const enc = encodeURIComponent
export const reportUrl = (date, shift, kind, room, examType) => {
  const query = new URLSearchParams()
  if (room) query.set('room', room)
  if (examType) query.set('exam_type', examType)
  return `/api/reports/${enc(date)}/${enc(shift)}/${kind}${query.size ? `?${query}` : ''}`
}
