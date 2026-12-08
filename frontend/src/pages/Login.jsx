import { useEffect, useState } from 'react'
import { api, auth } from '../api'
import { useApp } from '../components/ui'

const DEMO = [['cfo', 'CFO (management)'], ['accounthead', 'Account Head (sales)'], ['sowlead', 'SOW Lead (PMO)'],
  ['pmolead', 'PMO Lead'], ['pmohead', 'PMO Head'], ['finance', 'Finance'], ['admin', 'Admin']]

export default function Login() {
  const { setUser, toast } = useApp()
  const [email, setEmail] = useState('cfo@sandhata.com')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [sso, setSso] = useState(null)
  useEffect(() => {
    fetch('/api/auth/sso/config').then((r) => r.json()).then(setSso).catch(() => {})
    const h = new URLSearchParams(window.location.hash.slice(1))
    if (h.get('sso_token')) {
      auth.set(h.get('sso_token'))
      window.history.replaceState(null, '', '/login')
      api.get('/auth/me').then(setUser).catch((e) => toast(e.message, true))
    } else if (h.get('sso_error')) {
      toast({ no_project360_account: 'Your account is not set up in Project 360 yet. Ask an admin to add you.', domain_not_allowed: 'Use your Sandhata account.' }[h.get('sso_error')] || `Sign-in failed: ${h.get('sso_error')}`, true)
      window.history.replaceState(null, '', '/login')
    }
  }, [])
  const submit = async (e) => {
    e.preventDefault(); setBusy(true)
    try {
      const r = await api.post('/auth/login', { email, password })
      auth.set(r.token); setUser(r.user)
    } catch (err) { toast(err.message, true) } finally { setBusy(false) }
  }
  return (
    <div className="login">
      <div className="hero">
        <div className="brand" style={{ padding: 0 }}><img src="/favicon-64.png" alt="" /><div>Sandhata</div></div>
        <div>
          <h1>Project 360</h1>
          <p>One system from the first conversation with a client to cash in the bank: CRM, PMO hand-off, SOWs, purchase orders,
            resource forecasts, timesheet reconciliation, invoicing and live P&amp;L.</p>
        </div>
        <div className="steps">
          <span>① Deal closed-won → PMO inbox, automatically</span>
          <span>② SOW from template → review → client signature</span>
          <span>③ PO requested, chased and received</span>
          <span>④ Zoho People timesheets reconciled against forecast</span>
          <span>⑤ Milestone or month-end invoice → Revenue, cost, P&amp;L</span>
        </div>
      </div>
      <div className="panel">
        <form onSubmit={submit}>
          <h2>Sign in</h2>
          {sso?.enabled && <><a href="/api/auth/sso/login" className="btn primary" style={{ textAlign: 'center', display: 'block' }}>Sign in with {sso.label}</a>
            <div className="muted small" style={{ textAlign: 'center' }}>{sso.sso_only ? 'Password sign-in is for administrators only' : 'or use your password'}</div></>}
          <label className="f">Email<input value={email} onChange={(e) => setEmail(e.target.value)} type="email" required /></label>
          <label className="f">Password<input value={password} onChange={(e) => setPassword(e.target.value)} type="password" required /></label>
          <button className="primary" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
          <div className="muted small">
            Demo users (password <span className="mono">Project360!</span>):
            <div className="chips" style={{ marginTop: 6 }}>
              {DEMO.map(([k, l]) => <button type="button" className="chip" key={k} onClick={() => setEmail(`${k}@sandhata.com`)}>{l}</button>)}
            </div>
          </div>
        </form>
      </div>
    </div>
  )
}
