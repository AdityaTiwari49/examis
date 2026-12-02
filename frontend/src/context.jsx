import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { api, setCsrf, setUnauthorizedHandler } from './api.js'

/* ------------------------------------------------------------------ */
/* Auth: who is signed in, plus the CSRF token for this browser session */
/* ------------------------------------------------------------------ */
const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [user, setUser] = useState(undefined) // undefined = still checking
  const navigate = useNavigate()
  const location = useLocation()
  const locRef = useRef(location)
  locRef.current = location

  const refresh = useCallback(async () => {
    try {
      const me = await api.get('/api/auth/me')
      setCsrf(me.csrf)
      setUser(me.user)
    } catch {
      setUser(null)
    }
  }, [])

  useEffect(() => { refresh() }, [refresh])

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setUser(null)
      const here = locRef.current.pathname + locRef.current.search
      if (!here.startsWith('/login')) navigate(`/login?next=${encodeURIComponent(here)}`, { replace: true })
    })
  }, [navigate])

  const login = async (username, password) => {
    const res = await api.post('/api/auth/login', { username, password })
    setCsrf(res.csrf)
    setUser(res.user)
    return res.user
  }
  const logout = async () => {
    const res = await api.post('/api/auth/logout')
    setCsrf(res.csrf)
    setUser(null)
  }

  const value = useMemo(() => ({ user, login, logout, refresh }), [user, refresh])
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export const useAuth = () => useContext(AuthContext)

/* ------------------------------------------------------------------ */
/* Flash messages: survive exactly one navigation (like Flask flash())  */
/* ------------------------------------------------------------------ */
const FlashContext = createContext(null)

export function FlashProvider({ children }) {
  const [messages, setMessages] = useState([])
  const location = useLocation()
  const idRef = useRef(0)

  useEffect(() => {
    setMessages((ms) => ms.filter((m) => !m.seen).map((m) => ({ ...m, seen: true })))
  }, [location.pathname, location.search])

  const flash = useCallback((text, level = 'info') => {
    idRef.current += 1
    const now = Date.now()
    // a new message replaces older ones, except those raised together with it (e.g. upload summary + warnings)
    setMessages((ms) => [...ms.filter((m) => now - m.at < 150), { id: idRef.current, text, level, at: now, seen: false }])
  }, [])
  const dismiss = useCallback((id) => setMessages((ms) => ms.filter((m) => m.id !== id)), [])

  const value = useMemo(() => ({ messages, flash, dismiss }), [messages, flash, dismiss])
  return <FlashContext.Provider value={value}>{children}</FlashContext.Provider>
}

export const useFlash = () => useContext(FlashContext)

/* ------------------------------------------------------------------ */
/* Data loading hook                                                   */
/* ------------------------------------------------------------------ */
export function useApi(url, deps = []) {
  const [state, setState] = useState({ data: null, error: null, loading: true })
  const [tick, setTick] = useState(0)
  useEffect(() => {
    if (!url) { setState({ data: null, error: null, loading: false }); return }
    const ctrl = new AbortController()
    setState((s) => ({ ...s, loading: true, error: null }))
    api.get(url, { signal: ctrl.signal })
      .then((data) => setState({ data, error: null, loading: false }))
      .catch((error) => { if (error.name !== 'AbortError') setState({ data: null, error, loading: false }) })
    return () => ctrl.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [url, tick, ...deps])
  return { ...state, reload: () => setTick((t) => t + 1) }
}
