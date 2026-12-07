import { useCallback, useEffect, useState } from 'react'
import { Navigate, NavLink, Route, Routes, useNavigate } from 'react-router-dom'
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

const NAV = [
  ['Overview', [['/', 'Dashboard']]],
  ['CRM', [['/deals', 'Deals'], ['/accounts', 'Accounts']]],
  ['PMO', [['/intakes', 'PMO inbox', 'intakes'], ['/projects', 'Projects'], ['/sows', 'SOWs'], ['/templates', 'SOW templates'],
    ['/purchase-orders', 'Purchase orders', 'pos']]],
  ['Delivery & billing', [['/timesheets', 'Timesheets & recon'], ['/invoices', 'Invoicing']]],
  ['Insight', [['/reports', 'Reports & P&L'], ['/integrations', 'Integrations']]],
  ['Settings', [['/admin', 'Admin']]],
]

export default function App() {
  const [user, setUser] = useState(null)
  const [ready, setReady] = useState(false)
  const [t, setT] = useState({ msg: null, err: false })
  const toast = useCallback((msg, err = false) => setT({ msg, err }), [])

  useEffect(() => {
    if (!auth.token) { setReady(true); return }
    api.get('/auth/me').then(setUser).catch(() => auth.set(null)).finally(() => setReady(true))
  }, [])

  if (!ready) return null
  return (
    <AppCtx.Provider value={{ user, setUser, toast }}>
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
  const { user, setUser } = useApp()
  useEffect(() => {
    Promise.all([api.get('/pmo/intakes'), api.get('/purchase-orders')]).then(([i, p]) =>
      setCounts({ intakes: i.filter((x) => x.status === 'New').length, pos: p.filter((x) => x.overdue_follow_up).length }))
      .catch(() => {})
  }, [])
  return (
        <div className="shell">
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
              <span className="muted small">Lead → Deal → PMO → SOW → PO → Timesheets → Invoice → P&amp;L</span>
              <span className="row who">{user.name} · {user.title || user.role}
                <button className="sm" onClick={() => { auth.set(null); setUser(null); nav('/login') }}>Sign out</button></span>
            </div>
            <div className="page">
              <Routes>
                <Route path="/" element={<Dashboard />} />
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
        </div>
  )
}
