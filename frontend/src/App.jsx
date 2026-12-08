import { useCallback, useEffect, useState } from 'react'
import { Navigate, NavLink, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { api, auth } from './api'
import { AppCtx, Toast, useApp } from './components/ui'
import Login from './pages/Login'
import Dashboard from './pages/Dashboard'
import { Accounts, AccountDetail } from './pages/Accounts'
import { Deals, DealDetail } from './pages/Deals'
import Intakes from './pages/Intakes'
import { Projects, ProjectDetail } from './pages/Projects'
import SowDetail from './pages/SowDetail'
import { Sows, Templates } from './pages/Templates'
import PurchaseOrders from './pages/PurchaseOrders'
import Timesheets from './pages/Timesheets'
import Invoices from './pages/Invoices'
import Reports from './pages/Reports'
import Integrations from './pages/Integrations'
import Admin from './pages/Admin'
import { Conversations, FollowUps, Leaderboard, MyDay } from './pages/Sales'
import { Approvals, Exceptions } from './pages/Controls'
import { ProfileModal } from './components/Comms'

const NAV = [
  ['Overview', [['/my-day', 'My day', 'today'], ['/', 'Dashboard'], ['/exceptions', 'Exceptions', 'ex']]],
  ['CRM', [['/deals', 'Deals'], ['/accounts', 'Accounts'], ['/conversations', 'Conversations', 'wa'], ['/follow-ups', 'Follow-ups'], ['/leaderboard', 'Leaderboard']]],
  ['PMO', [['/intakes', 'PMO inbox', 'intakes'], ['/projects', 'Projects'], ['/sows', 'SOWs'], ['/templates', 'SOW templates'],
    ['/purchase-orders', 'Purchase orders', 'pos']]],
  ['Delivery & billing', [['/timesheets', 'Timesheets & recon'], ['/invoices', 'Invoicing'], ['/approvals', 'Approvals', 'ap']]],
  ['Insight', [['/reports', 'Reports & P&L'], ['/integrations', 'Integrations']]],
  ['Settings', [['/admin', 'Admin']]],
]

export default function App() {
  const [user, setUser] = useState(null)
  const [cfg, setCfg] = useState({ crm_source: 'project360', service_lines: [], modes: {} })
  const [ready, setReady] = useState(false)
  const [t, setT] = useState({ msg: null, err: false })
  const toast = useCallback((msg, err = false) => setT({ msg, err }), [])

  useEffect(() => {
    if (!auth.token) { setReady(true); return }
    api.get('/auth/me').then((u) => { setUser(u); return api.get('/app-config').then(setCfg) }).catch(() => auth.set(null)).finally(() => setReady(true))
  }, [])

  if (!ready) return null
  return (
    <AppCtx.Provider value={{ user, setUser: (u) => { setUser(u); if (u) api.get('/app-config').then(setCfg).catch(() => {}) }, toast, cfg }}>
      <Routes>
        <Route path="/login" element={user ? <Navigate to="/" /> : <Login />} />
        <Route path="/*" element={user ? <Shell /> : <Navigate to="/login" />} />
      </Routes>
      <Toast {...t} onDone={() => setT({ msg: null })} />
    </AppCtx.Provider>
  )
}

function Shell() {
  const [counts, setCounts] = useState({})
  const nav = useNavigate()
  const loc = useLocation()
  const { user, setUser } = useApp()
  const [menu, setMenu] = useState(false)
  const [profile, setProfile] = useState(false)
  useEffect(() => { setMenu(false) }, [loc.pathname])
  useEffect(() => {
    const load = () => Promise.all([api.get('/pmo/intakes'), api.get('/purchase-orders'), api.get('/my-day'), api.get('/whatsapp/threads'), api.get('/exceptions'), api.get('/approvals')]).then(([i, p, d, w, ex, ap]) =>
      setCounts({ intakes: i.filter((x) => x.status === 'New').length, pos: p.filter((x) => x.overdue_follow_up).length,
        ex: ex.summary.high, ap: ap.filter((a) => a.can_decide).length,
        today: d.follow_ups.filter((f) => f.bucket !== 'Upcoming').length, wa: w.filter((t) => t.awaiting_reply).length }))
      .catch(() => {})
    load()
    const t = setInterval(load, 60000)
    return () => clearInterval(t)
  }, [])
  return (
        <div className={`shell ${menu ? 'menu-open' : ''}`}>
          <nav className="nav">
            <div className="brand"><span className="ring" /><div>Project 360<small>Sandhata Lead-to-Cash</small></div></div>
            {NAV.map(([sec, items]) => (
              <div key={sec}>
                <div className="sec">{sec}</div>
                {items.map(([to, label, c]) => (
                  <NavLink key={to} to={to} end={to === '/'}>{label}{c && counts[c] > 0 && <span className="count">{counts[c]}</span>}</NavLink>
                ))}
              </div>
            ))}
          </nav>
          <div className="main">
            <div className="topbar">
              <button className="hamburger" aria-label="Menu" onClick={() => setMenu((m) => !m)}>☰</button>
              <span className="muted small crumb">Lead → Deal → PMO → SOW → PO → Timesheets → Invoice → P&amp;L</span>
              <span className="row who"><button className="link" onClick={() => setProfile(true)} title="My profile: phone and password">{user.name} · {user.title || user.role}</button>
                <button className="sm" onClick={() => { auth.set(null); setUser(null); nav('/login') }}>Sign out</button></span>
            </div>
            <div className="page">
              <Routes>
                <Route path="/" element={<Dashboard />} />
                <Route path="/my-day" element={<MyDay />} />
                <Route path="/leaderboard" element={<Leaderboard />} />
                <Route path="/conversations" element={<Conversations />} />
                <Route path="/follow-ups" element={<FollowUps />} />
                <Route path="/exceptions" element={<Exceptions />} />
                <Route path="/approvals" element={<Approvals />} />
                <Route path="/accounts" element={<Accounts />} />
                <Route path="/accounts/:id" element={<AccountDetail />} />
                <Route path="/deals" element={<Deals />} />
                <Route path="/deals/:id" element={<DealDetail />} />
                <Route path="/intakes" element={<Intakes />} />
                <Route path="/projects" element={<Projects />} />
                <Route path="/projects/:id" element={<ProjectDetail />} />
                <Route path="/sows" element={<Sows />} />
                <Route path="/sows/:id" element={<SowDetail />} />
                <Route path="/templates" element={<Templates />} />
                <Route path="/purchase-orders" element={<PurchaseOrders />} />
                <Route path="/timesheets" element={<Timesheets />} />
                <Route path="/invoices" element={<Invoices />} />
                <Route path="/reports" element={<Reports />} />
                <Route path="/integrations" element={<Integrations />} />
                <Route path="/admin" element={<Admin />} />
                <Route path="*" element={<Navigate to="/" />} />
              </Routes>
            </div>
          </div>
          <div className="nav-scrim" onClick={() => setMenu(false)} />
          <nav className="tabbar">
            {[['/my-day', '☀', 'My day', 'today'], ['/deals', '◆', 'Deals'], ['/conversations', '💬', 'Chats', 'wa'], ['/leaderboard', '🏆', 'Board']].map(([to, i, l, c]) => (
              <NavLink key={to} to={to}><span className="ti">{i}{c && counts[c] > 0 && <em>{counts[c]}</em>}</span>{l}</NavLink>))}
            <button onClick={() => setMenu(true)}><span className="ti">☰</span>More</button>
          </nav>
          {profile && <ProfileModal onClose={() => setProfile(false)} />}
        </div>
  )
}
