import { Link, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { AppShell, PublicShell } from './components/Layout.jsx'
import { Loading } from './components/ui.jsx'
import { useAuth } from './context.jsx'
import Compare from './pages/Compare.jsx'
import Dashboard from './pages/Dashboard.jsx'
import Datesheet from './pages/Datesheet.jsx'
import Generate from './pages/Generate.jsx'
import Eligibility from './pages/Eligibility.jsx'
import Login from './pages/Login.jsx'
import Lookup from './pages/Lookup.jsx'
import Plan from './pages/Plan.jsx'
import Records from './pages/Records.jsx'
import Upload from './pages/Upload.jsx'

function RequireAuth() {
  const { user } = useAuth()
  const location = useLocation()
  if (user === undefined) return <div className="boot"><Loading /></div>
  if (!user) return <Navigate to={`/login?next=${encodeURIComponent(location.pathname + location.search)}`} replace />
  return <AppShell />
}

/** Public pages (seat lookup); signed-in staff see them inside the app shell. */
function PublicRoute({ children }) {
  const { user } = useAuth()
  if (user === undefined) return <div className="boot"><Loading /></div>
  return user ? <AppShell>{children}</AppShell> : <PublicShell>{children}</PublicShell>
}

function NotFound() {
  const { user } = useAuth()
  return (
    <div className="error-page">
      <div className="code">404</div>
      <h1 style={{ margin: '10px 0 8px' }}>Page not found</h1>
      <p className="muted" style={{ marginBottom: 20 }}>The page you asked for does not exist.</p>
      <div className="actions">
        {user && <Link className="btn primary" to="/">Back to sessions</Link>}
        <Link className="btn" to="/lookup">Seat lookup</Link>
      </div>
    </div>
  )
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/lookup" element={<PublicRoute><Lookup /></PublicRoute>} />
      <Route path="/designer" element={<Navigate to="/" replace />} />
      <Route element={<RequireAuth />}>
        <Route path="/" element={<Dashboard />} />
        <Route path="/datesheet" element={<Datesheet />} />
        <Route path="/upload" element={<Upload />} />
        <Route path="/records" element={<Records />} />
        <Route path="/eligibility" element={<Eligibility />} />
        <Route path="/generate/:date/:shift" element={<Generate />} />
        <Route path="/plan/:date/:shift" element={<Plan />} />
        <Route path="/compare/:date/:shift" element={<Compare />} />
      </Route>
      <Route path="*" element={<NotFound />} />
    </Routes>
  )
}
