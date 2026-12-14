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
import Executive from './pages/Executive'
import Integrations from './pages/Integrations'
import Admin from './pages/Admin'
import { Conversations, FollowUps, Leaderboard, MyDay } from './pages/Sales'
import { Approvals, Exceptions } from './pages/Controls'
import { ProfileModal } from './components/Comms'

// Sidebar: collapsible groups (Zoho style). Items: [path, label, count key, feature flag, roles]
const DELIVERY_ROLES = ['admin', 'pmo', 'finance', 'management'] // the server refuses sales here (story #3)
const NAV = [
  ['Home', [['/', 'Dashboard'], ['/exceptions', 'Exceptions', 'ex'], ['/approvals', 'Approvals', 'ap']]],
  ['Sales', [['/deals', 'Deals'], ['/accounts', 'Accounts']]],
  ['Activities', [['/my-day', 'My day', 'today'], ['/conversations', 'Conversations', 'wa', 'conversations'], ['/follow-ups', 'Follow-ups', null, 'follow_ups'],
    ['/leaderboard', 'Leaderboard']]],
  ['PMO', [['/intakes', 'PMO inbox', 'intakes'], ['/projects', 'Projects'], ['/sows', 'SOWs'], ['/templates', 'SOW templates'],
    ['/purchase-orders', 'Purchase orders', 'pos']]],
  ['Delivery & Billing', [['/timesheets', 'Timesheets & recon', null, null, DELIVERY_ROLES], ['/invoices', 'Invoicing', null, null, DELIVERY_ROLES]]],
  ['Reports', [['/executive', 'Executive reports', null, null, ['admin', 'management', 'finance']], ['/reports', 'Reports & P&L']]],
  ['Setup', [['/integrations', 'Integrations'], ['/admin', 'Admin']]],
]

const Folder = () => (
  <svg className="gi" viewBox="0 0 20 20" aria-hidden="true"><path d="M2 5.5A1.5 1.5 0 0 1 3.5 4h4l1.6 1.8h7.4A1.5 1.5 0 0 1 18 7.3v7.2a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 2 14.5z" fill="currentColor" /></svg>
)
const Chevron = ({ open }) => (
  <svg className={`chev ${open ? 'open' : ''}`} viewBox="0 0 20 20" aria-hidden="true"><path d="M6 8l4 4 4-4" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" /></svg>
)

function loadOpen() {
  try { return JSON.parse(localStorage.getItem('p360.nav') || 'null') } catch { return null }
}

function SideNav({ counts }) {
  const { cfg, user } = useApp()
  const loc = useLocation()
  const groups = NAV.map(([g, items]) => [g, items.filter(([, , , f, roles]) => (!f || cfg.features?.[f]) && (!roles || roles.includes(user.role)))]).filter(([, items]) => items.length)
  const isActive = (to) => (to === '/' ? loc.pathname === '/' : loc.pathname === to || loc.pathname.startsWith(to + '/'))
  const current = groups.find(([, items]) => items.some(([to]) => isActive(to)))?.[0]
  const [open, setOpen] = useState(() => loadOpen() || { Home: true, Sales: true })
  useEffect(() => { if (current && !open[current]) setOpen((o) => ({ ...o, [current]: true })) }, [current])
  useEffect(() => { try { localStorage.setItem('p360.nav', JSON.stringify(open)) } catch { /* private mode */ } }, [open])
  return groups.map(([g, items]) => {
    const isOpen = !!open[g]
    const total = items.reduce((n, [, , c]) => n + (c && counts[c] > 0 ? counts[c] : 0), 0)
    return (
      <div key={g} className={`grp ${isOpen ? 'open' : ''} ${current === g ? 'has-active' : ''}`}>
        <button className="grp-h" aria-expanded={isOpen} onClick={() => setOpen((o) => ({ ...o, [g]: !isOpen }))}>
          <Folder /><span className="grp-l">{g}</span>
          {!isOpen && total > 0 && <span className="count">{total}</span>}
          <Chevron open={isOpen} />
        </button>
        {isOpen && <div className="grp-items">
          {items.map(([to, label, c]) => (
            <NavLink key={to} to={to} end={to === '/'}>{label}{c && counts[c] > 0 && <span className="count">{counts[c]}</span>}</NavLink>
          ))}
        </div>}
      </div>
    )
  })
}

export default function App() {
  const [user, setUser] = useState(null)
  const [cfg, setCfg] = useState({ crm_source: 'zoho_crm', service_lines: [], modes: {}, features: {} })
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
  const { user, setUser, cfg } = useApp()
  const fuOn = !!cfg.features?.follow_ups
  const convOn = !!cfg.features?.conversations
  const [menu, setMenu] = useState(false)
  const [profile, setProfile] = useState(false)
  useEffect(() => { setMenu(false) }, [loc.pathname])
  useEffect(() => {
    const load = () => Promise.all([api.get('/pmo/intakes'), api.get('/purchase-orders'), api.get('/my-day'), convOn ? api.get('/whatsapp/threads') : [], api.get('/exceptions'), api.get('/approvals')]).then(([i, p, d, w, ex, ap]) =>
      setCounts({ intakes: i.filter((x) => x.status === 'New').length, pos: p.filter((x) => x.overdue_follow_up).length,
        ex: ex.summary.high, ap: ap.filter((a) => a.can_decide).length,
        today: (d.follow_ups || []).filter((f) => f.bucket !== 'Upcoming').length, wa: w.filter((t) => t.awaiting_reply).length }))
      .catch(() => {})
    load()
    const t = setInterval(load, 60000)
    return () => clearInterval(t)
  }, [convOn])
  return (
        <div className={`shell ${menu ? 'menu-open' : ''}`}>
          <nav className="nav">
            <div className="brand"><img src="/favicon-64.png" alt="" /><div>Project 360<small>Sandhata Lead-to-Cash</small></div></div>
            <SideNav counts={counts} />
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
                {convOn && <Route path="/conversations" element={<Conversations />} />}
                {fuOn && <Route path="/follow-ups" element={<FollowUps />} />}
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
                <Route path="/executive" element={<Executive />} />
                <Route path="/integrations" element={<Integrations />} />
                <Route path="/admin" element={<Admin />} />
                <Route path="*" element={<Navigate to="/" />} />
              </Routes>
            </div>
          </div>
          <div className="nav-scrim" onClick={() => setMenu(false)} />
          <nav className="tabbar">
            {[['/my-day', '☀', 'My day', 'today'], ['/deals', '◆', 'Deals'], ...(convOn ? [['/conversations', '💬', 'Chats', 'wa']] : []), ['/leaderboard', '🏆', 'Board']].map(([to, i, l, c]) => (
              <NavLink key={to} to={to}><span className="ti">{i}{c && counts[c] > 0 && <em>{counts[c]}</em>}</span>{l}</NavLink>))}
            <button onClick={() => setMenu(true)}><span className="ti">☰</span>More</button>
          </nav>
          {profile && <ProfileModal onClose={() => setProfile(false)} />}
        </div>
  )
}
