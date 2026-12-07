import { useState } from 'react'
import { api, fmt } from '../api'
import { Badge, FormModal, Table, Tabs, useAction, useApp, useLoad } from '../components/ui'

export default function Integrations() {
  const [s, reload] = useLoad('/integrations/status')
  const [events] = useLoad('/integrations/events?limit=150')
  const [tab, setTab] = useState('Zoho')
  const { user } = useApp()
  if (!s) return <div className="empty">Loading…</div>
  return (
    <>
      <div className="page-head"><div><h1>Integrations</h1><p>How Project 360 talks to Zoho People, Zoho Analytics and any other system.</p></div></div>
      <Tabs tabs={['Zoho', 'Event log', ...(user.role === 'admin' ? ['Webhooks'] : []), 'API']} on={tab} set={setTab} />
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
