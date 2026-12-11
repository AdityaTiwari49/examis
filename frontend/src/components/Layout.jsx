import { useState } from 'react'
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { useAuth, useFlash } from '../context.jsx'
import { setTheme } from '../theme.js'
import { Brand, Flashes, Icon } from './ui.jsx'

/** Signed-in shell: sidebar + content. Public pages use PublicShell instead. */
export function AppShell({ children }) {
  const { user, logout } = useAuth()
  const { flash } = useFlash()
  const navigate = useNavigate()
  const [dark, setDark] = useState(() => document.documentElement.dataset.theme === 'dark')

  const toggleTheme = () => {
    setTheme(dark ? 'light' : 'dark')
    setDark(!dark)
  }

  const signOut = async () => {
    await logout()
    flash('You have been signed out.', 'info')
    navigate('/login')
  }
  const { pathname } = useLocation()
  const inSessions = pathname === '/' || pathname.startsWith('/plan/') || pathname.startsWith('/compare/')

  return (
    <div className="shell">
      <aside className="sidebar">
        <Link className="brand" to="/"><Brand /></Link>
        <nav className="nav" aria-label="Main">
          <Link to="/" aria-current={inSessions ? 'page' : undefined}>{Icon.sessions}Sessions</Link>
          <NavLink to="/upload">{Icon.upload}Upload data</NavLink>
          <NavLink to="/records">{Icon.records}Records</NavLink>
          <NavLink to="/eligibility">{Icon.eligibility}Eligibility</NavLink>
          <NavLink to="/datesheet">{Icon.datesheet}Datesheet</NavLink>
          <span className="nav-sep">For students</span>
          <NavLink to="/lookup">{Icon.search}Seat lookup</NavLink>
        </nav>
        <div className="sidebar-foot">
          <div>Signed in as <strong>{user}</strong></div>
          <button className="linklike" type="button" onClick={signOut}>Sign out</button>
          <button className="theme-toggle" type="button" role="switch" aria-checked={dark} onClick={toggleTheme}>
            Dark mode <span className="theme-toggle-track" aria-hidden="true" />
          </button>
        </div>
      </aside>
      <main className="main"><div className="wrap">
        <Flashes />
        {children ?? <Outlet />}
      </div></main>
    </div>
  )
}

export function PublicShell({ children }) {
  return (
    <>
      <header className="public-top">
        <Link className="brand" to="/lookup"><Brand sub="G.L. Bajaj Institute of Technology & Management" /></Link>
        <nav className="public-nav">
          <NavLink to="/lookup">Find my seat</NavLink>
          <Link className="signin" to="/login">Examination cell sign in</Link>
        </nav>
      </header>
      <main className="public-main">
        <Flashes />
        {children}
      </main>
    </>
  )
}
