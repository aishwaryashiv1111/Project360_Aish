import { useState } from 'react'
import { api, fmt } from '../api'
import { Badge, FormModal, Table, Tabs, useAction, useApp, useLoad } from '../components/ui'
import { Link } from 'react-router-dom'
import { hasRole } from '../roles'

export default function Integrations() {
  const [s, reload] = useLoad('/integrations/status')
  const [events] = useLoad('/integrations/events?limit=150')
  const [tab, setTab] = useState('CRM & accounting')
  const { user, cfg } = useApp()
  if (!s) return <div className="empty">Loading…</div>
  return (
    <>
      <div className="page-head"><div><h1>Integrations</h1><p>How Project 360 talks to Zoho People, Zoho Analytics and any other system.</p></div></div>
      <Tabs tabs={['CRM & accounting', 'Zoho', ...(cfg.features?.conversations ? ['Calls & WhatsApp'] : []), 'Event log', ...(hasRole(user, 'admin') ? ['Webhooks'] : []), 'API']} on={tab} set={setTab} />
      {tab === 'Calls & WhatsApp' && cfg.features?.conversations && <CommsSetup s={s} />}
      {tab === 'CRM & accounting' && <CoreSetup reload={reload} />}
      {tab === 'Zoho' && (
        <>
          <div className={`alert ${s.zoho_mode === 'live' ? 'ok' : 'info'}`}>
            Mode: <b>{s.zoho_mode}</b>. {s.zoho_mode === 'live' ? 'Calls go to your Zoho organisation.' : 'Simulated Zoho data is used so every screen works now. Set ZOHO_MODE=live and the OAuth secrets to connect (see README).'}
            {' '}Credentials present: <b>{s.live_credentials_present ? 'yes' : 'no'}</b>.
          </div>
          <div className="grid g2" style={{ marginBottom: 16 }}>
            <div className="card"><h2>Zoho People</h2>
              <p className="muted">Pulls time logs (staff, job code, project, approver, hours per day) and employees. Used by month-end reconciliation and actual cost.</p>
              <div className="meta"><div><span>API base</span><b className="mono">{s.zoho_people.base_url}</b></div><div><span>Scopes</span><b className="mono small">ZOHOPEOPLE.timetracker.READ, ZOHOPEOPLE.forms.READ</b></div></div></div>
            <div className="card"><h2>Zoho Analytics</h2>
              <p className="muted">Inbound: Consolidated Timesheet Report view. Outbound: deals, projects, invoices, P&amp;L and monthly tables for management dashboards.</p>
              <div className="meta"><div><span>API base</span><b className="mono">{s.zoho_analytics.base_url}</b></div>
                <div><span>Workspace</span><b>{s.zoho_analytics.workspace_set ? 'configured' : 'not set'}</b></div><div><span>CTR view</span><b>{s.zoho_analytics.ctr_view_set ? 'configured' : 'not set'}</b></div></div></div>
          </div>
          <div className="card flush"><div className="row" style={{ justifyContent: 'space-between', padding: '14px 18px 0' }}><h2>Recent runs</h2><button className="sm" onClick={reload}>Refresh</button></div>
            <Table rows={s.runs} empty="No runs yet. Sync timesheets or push to Zoho Analytics." cols={[{ h: 'When', r: (r) => new Date(r.created_at).toLocaleString('en-GB') },
              { h: 'Integration', k: 'integration' }, { h: 'Mode', k: 'mode' }, { h: 'Status', r: (r) => <Badge s={r.status} /> },
              { h: 'Detail', r: (r) => <span className="mono small">{JSON.stringify(r.detail).slice(0, 140)}</span> }]} /></div>
        </>
      )}
      {tab === 'Event log' && <div className="card flush"><Table rows={events} cols={[{ h: '#', k: 'id' }, { h: 'When', r: (e) => new Date(e.created_at).toLocaleString('en-GB') },
        { h: 'Event', r: (e) => <span className="mono">{e.type}</span> }, { h: 'Payload', r: (e) => <span className="mono small">{JSON.stringify(e.payload).slice(0, 160)}</span> },
        { h: 'Webhooks', r: (e) => e.delivered?.length ? e.delivered.map((d) => d.status || 'err').join(', ') : '—' }]} /></div>}
      {tab === 'Webhooks' && <Webhooks types={s.event_types} />}
      {tab === 'API' && <div className="card"><h2>REST API</h2>
        <p>Every screen uses the same REST API, so other systems can read and write anything. Interactive docs: <a href="/api/docs" target="_blank" rel="noreferrer">/api/docs</a> (when served by the backend) or the same path on port 8000.</p>
        <p>Authenticate with <span className="mono">POST /api/auth/login</span> and send <span className="mono">Authorization: Bearer &lt;token&gt;</span>. Webhooks are signed with HMAC-SHA256 in the <span className="mono">X-P360-Signature</span> header.</p>
        <h3>Events</h3><div className="chips">{s.event_types.map((t) => <span key={t} className="chip">{t}</span>)}</div></div>}
    </>
  )
}

function Webhooks({ types }) {
  const [rows, reload] = useLoad('/integrations/webhooks')
  const [show, setShow] = useState(false)
  const act = useAction()
  return (
    <>
      <div className="row" style={{ justifyContent: 'flex-end', marginBottom: 12 }}><button className="primary" onClick={() => setShow(true)}>Add webhook</button></div>
      <div className="card flush"><Table rows={rows} empty="No subscribers" cols={[{ h: 'URL', r: (h) => <span className="mono">{h.url}</span> }, { h: 'Events', r: (h) => h.events.join(', ') },
        { h: 'Secret', r: (h) => <span className="mono small">{h.secret}</span> }, { h: 'Created', r: (h) => fmt.date(h.created_at) },
        { h: '', r: (h) => <button className="sm danger" onClick={async () => { await act(() => api.del(`/integrations/webhooks/${h.id}`), 'Removed'); reload() }}>Remove</button> }]} /></div>
      {show && <FormModal title="Add webhook" onClose={() => setShow(false)} initial={{ events: '*' }}
        fields={[{ k: 'url', label: 'URL', required: true, full: true }, { k: 'events', label: 'Events (comma separated, * for all)', full: true, help: types.join(', ') }]}
        onSubmit={async (v) => { await act(() => api.post('/integrations/webhooks', { url: v.url, events: v.events.split(',').map((x) => x.trim()).filter(Boolean) }), 'Webhook added'); setShow(false); reload() }} />}
    </>
  )
}

function Mode({ m }) { return <Badge s={m === 'live' ? 'Live' : 'Mock (simulated)'} tone={m === 'live' ? 'green' : 'amber'} /> }

function CommsSetup({ s }) {
  const ex = s.exotel, wa = s.whatsapp
  return (
    <>
      {!s.public_base_url && <div className="alert">Set <span className="mono">PUBLIC_BASE_URL</span> to this app's public HTTPS address so Exotel and Meta can send call results and incoming messages back. In Codespaces, make port 8000 public and use its forwarded address. Without it, calls still work: Project 360 polls Exotel for the result.</div>}
      <div className="grid g2">
        <div className="card"><div className="row" style={{ justifyContent: 'space-between' }}><h2>Exotel: dialer and call recording</h2><Mode m={ex.mode} /></div>
          <p className="muted">Click Call on any contact. Exotel rings your phone first, then the client, records the call (unless the contact opted out) and logs it on the deal.</p>
          <div className="meta" style={{ marginBottom: 12 }}><div><span>Credentials</span><b>{ex.configured ? 'Set' : 'Not set'}</b></div><div><span>API cluster</span><b className="mono">{ex.subdomain}</b></div>
            <div><span>ExoPhone (caller ID)</span><b>{ex.caller_id || '—'}</b></div><div><span>Recording</span><b>{ex.recording ? 'On' : 'Off'}</b></div></div>
          <h3>Set up</h3>
          <ol className="small" style={{ paddingLeft: 18, lineHeight: 1.7 }}>
            <li>In Exotel: Settings → API settings, copy the API key, API token and Account SID. Note your ExoPhone number.</li>
            <li>Add Codespaces secrets <span className="mono">EXOTEL_API_KEY, EXOTEL_API_TOKEN, EXOTEL_SID, EXOTEL_CALLER_ID</span>, a random <span className="mono">EXOTEL_WEBHOOK_TOKEN</span>, and <span className="mono">EXOTEL_SUBDOMAIN</span> (api.in.exotel.com for Mumbai, api.exotel.com for Singapore).</li>
            <li>Add a recording notice to your ExoPhone greeting (e.g. “This call may be recorded for quality and training”). UK GDPR and Indian rules expect callers to be told.</li>
            <li>Each salesperson adds their own phone number under their profile (click your name, top right).</li>
          </ol>
          {ex.callback_url && <p className="small">Status callback: <span className="mono">{ex.callback_url}</span></p>}
        </div>
        <div className="card"><div className="row" style={{ justifyContent: 'space-between' }}><h2>WhatsApp Business (Meta Cloud API)</h2><Mode m={wa.mode} /></div>
          <p className="muted">Send and receive WhatsApp from the deal or contact. Every message is stored on the contact and deal; client replies arrive in Conversations.</p>
          <div className="meta" style={{ marginBottom: 12 }}><div><span>Credentials</span><b>{wa.configured ? 'Set' : 'Not set'}</b></div><div><span>Graph API</span><b className="mono">{wa.graph_version}</b></div>
            <div><span>App secret (signature check)</span><b>{wa.app_secret_set ? 'Set' : 'Not set'}</b></div><div><span>Verify token</span><b>{wa.verify_token_set ? 'Set' : 'Not set'}</b></div></div>
          <h3>Set up</h3>
          <ol className="small" style={{ paddingLeft: 18, lineHeight: 1.7 }}>
            <li>In Meta Business Suite: create a WhatsApp Business account, add and verify Sandhata's business number, and create a System User with a permanent access token.</li>
            <li>Add Codespaces secrets <span className="mono">WHATSAPP_TOKEN, WHATSAPP_PHONE_NUMBER_ID, WHATSAPP_APP_SECRET</span> and a random <span className="mono">WHATSAPP_VERIFY_TOKEN</span>.</li>
            <li>In the Meta app: WhatsApp → Configuration → Callback URL {wa.webhook_url ? <span className="mono">{wa.webhook_url}</span> : <span className="mono">PUBLIC_BASE_URL/api/webhooks/whatsapp</span>}, same verify token, subscribe to <span className="mono">messages</span>.</li>
            <li>Create message templates in WhatsApp Manager, get them approved, then add them in Admin → WhatsApp templates.</li>
          </ol>
        </div>
      </div>
    </>
  )
}

function CoreSetup({ reload }) {
  const { cfg, user, toast } = useApp()
  const act = useAction()
  const [ents] = useLoad('/admin/entities')
  const m = cfg.modes || {}
  return (
    <div className="grid g2">
      <div className="card"><div className="row" style={{ justifyContent: 'space-between' }}><h2>Zoho CRM → Project 360</h2><Mode m={m.zoho_crm} /></div>
        <p className="muted">CRM source of truth: <b>{cfg.crm_source === 'zoho_crm' ? 'Zoho CRM' : 'Project 360 CRM'}</b>. With Zoho CRM as the source, deals stay in Zoho; Closed-Won deals sync in every 15 minutes (or instantly by webhook) and land in the PMO inbox.</p>
        <ol className="small" style={{ paddingLeft: 18, lineHeight: 1.7 }}>
          <li>Set <span className="mono">CRM_SOURCE=zoho_crm</span>, <span className="mono">ZOHO_CRM_MODE=live</span>; the Zoho OAuth client needs scope <span className="mono">ZohoCRM.modules.READ</span>.</li>
          <li>Zoho CRM → Workflow rule on Deals, "Stage is Closed Won" → Webhook <span className="mono">POST /api/webhooks/zoho-crm?token=…</span> with <span className="mono">deal_id</span>.</li>
          <li>Owners are matched by email to Project 360 users; deals without an Account Head show up in Exceptions.</li>
        </ol>
        {['sales', 'pmo', 'admin'].includes(user.role) && <button onClick={async () => { const r = await act(() => api.post('/integrations/zoho-crm/sync')); toast(`Zoho CRM (${r.mode}): ${r.deals} deals, ${r.handed_to_pmo} handed to PMO`); reload() }}>Sync now</button>}
      </div>
      <div className="card"><div className="row" style={{ justifyContent: 'space-between' }}><h2>Project 360 → Zoho Books / Xero</h2><Mode m={m.accounting} /></div>
        <p className="muted">Project 360 validates the invoice (SOW, PO balance, reconciliation); the accounting system issues the legal invoice and tracks payment. Payments sync back hourly.</p>
        <Table rows={ents} cols={[{ h: 'Entity', r: (e) => `${e.code} · ${e.name}` }, { h: 'Invoices issued in', r: (e) => ({ zoho_books: 'Zoho Books', xero: 'Xero' }[e.accounting_system] || 'Project 360') },
          { h: 'Tax code', k: 'accounting_tax_code' }]} />
        <ol className="small" style={{ paddingLeft: 18, lineHeight: 1.7, marginTop: 10 }}>
          <li>Zoho Books: <span className="mono">ZOHO_BOOKS_ORG_ID</span>, Zoho OAuth scope <span className="mono">ZohoBooks.fullaccess.all</span>.</li>
          <li>Xero: a custom connection (<span className="mono">XERO_CLIENT_ID / SECRET</span>) is simplest; Xero's rotating refresh tokens are stored in the database in OAuth mode.</li>
          <li>Map each entity and its tax code in <Link to="/admin">Admin → Billing entities</Link>; then <span className="mono">ACCOUNTING_MODE=live</span>.</li>
        </ol>
        {['finance', 'admin'].includes(user.role) && <button onClick={async () => { const r = await act(() => api.post('/integrations/accounting/sync-payments')); toast(`Payments: ${r.checked} checked, ${r.marked_paid} paid`); reload() }}>Sync payments now</button>}
      </div>
    </div>
  )
}
