import { useState } from 'react'
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router-dom'
import { Brand, Flashes } from '../components/ui.jsx'
import { useAuth, useFlash } from '../context.jsx'

const safeNext = (n) => (n && n.startsWith('/') && !n.startsWith('//') ? n : '/')
const PALETTE = ['#DCE8FB', '#FBE3D6', '#DDF2E3', '#F3E1F7']

export default function Login() {
  const { user, login } = useAuth()
  const { flash } = useFlash()
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const [form, setForm] = useState({ username: '', password: '' })
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const next = safeNext(params.get('next'))

  if (user) return <Navigate to={next} replace />

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      const name = await login(form.username.trim(), form.password)
      flash(`Welcome back, ${name}.`, 'success')
      navigate(next, { replace: true })
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  // Illustrative hall: four papers interleaved so no two neighbours match.
  const seats = []
  for (let r = 0; r < 4; r++) for (let c = 0; c < 8; c++)
    seats.push(<i key={`${r}-${c}`} style={{ background: PALETTE[((r + c) % 2) + 2 * ((Math.floor(c / 2) + r) % 2)] }} />)

  return (
    <div className="login-page">
      <section className="login-art">
        <div>
          <Link className="brand" to="/lookup"><Brand sub="G.L. Bajaj Institute of Technology & Management" /></Link>
          <h1>Every candidate, one seat, no same-paper neighbours.</h1>
          <p>Upload students, the date sheet and rooms. ExamEZ builds the candidate list for each shift, seats them
            with the graph-coloring algorithm and prints the charts, attendance sheets and notices.</p>
        </div>
        <div className="hall" aria-hidden="true"><span className="desk-bar" />{seats}</div>
      </section>
      <section className="login-form-wrap">
        <form className="login-card" onSubmit={submit}>
          <div>
            <h2>Examination cell sign in</h2>
            <p className="muted" style={{ marginTop: 6 }}>
              Students don’t need an account — use the <Link to="/lookup">seat lookup</Link>.
            </p>
          </div>
          <Flashes />
          {error && <div className="flash error" role="alert">{error}</div>}
          <div className="field">
            <label htmlFor="username">Username</label>
            <input id="username" type="text" autoComplete="username" required autoFocus value={form.username}
                   onChange={(e) => setForm({ ...form, username: e.target.value })} />
          </div>
          <div className="field">
            <label htmlFor="password">Password</label>
            <input id="password" type="password" autoComplete="current-password" required value={form.password}
                   onChange={(e) => setForm({ ...form, password: e.target.value })} />
          </div>
          <button className="btn primary" type="submit" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
          <p className="hint">First run? The default account is set by <code>CEMAS_ADMIN_USER</code> /{' '}
            <code>CEMAS_ADMIN_PASSWORD</code> in <code>backend/.env</code> (see README).</p>
        </form>
      </section>
    </div>
  )
}
