import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, fmt } from '../api'
import { Badge, CURRENCIES, ENTITIES, FormModal, Table, opts, useAction, useApp, useLoad } from '../components/ui'
import AccountPicker from '../components/AccountPicker'

export function Projects() {
  const [rows, reload] = useLoad('/projects')
  const [accounts, reloadAccounts] = useLoad('/crm/accounts')
  const [users] = useLoad('/users')
  const [show, setShow] = useState(false)
  const act = useAction()
  const nav = useNavigate()
  return (
    <>
      <div className="page-head">
        <div><h1>Projects</h1><p>Created automatically from Closed-Won deals, or manually for internal / migrated work.</p></div>
        <button onClick={() => setShow(true)}>New project (manual)</button>
      </div>
      <div className="card flush">
        <Table rows={rows} onRow={(p) => nav(`/projects/${p.id}`)} cols={[
          { h: 'Code', r: (p) => <b>{p.code}</b> }, { h: 'Project', k: 'name' }, { h: 'Account', k: 'account' }, { h: 'Service line', k: 'service_line' }, { h: 'PM', k: 'pm' },
          { h: 'Entity', k: 'entity_code' }, { h: 'SOWs', n: 1, k: 'sow_count' }, { h: 'Signed value', n: 1, r: (p) => fmt.money(p.contract_value, p.currency) },
          { h: 'Status', r: (p) => <Badge s={p.status} /> },
        ]} />
      </div>
      {show && <FormModal title="New project" onClose={() => setShow(false)} initial={{ currency: 'GBP', entity_code: 'UK' }}
        fields={[{ k: 'name', label: 'Name', required: true, full: true }, { k: 'account_id', label: 'Account', required: true, full: true, type: 'custom', render: ({ value, onChange, set }) => (
            <AccountPicker value={value} accounts={accounts} users={users} required onCreated={reloadAccounts}
              onChange={(id, a) => { onChange(id); if (a?.entity_code) set('entity_code', a.entity_code) }} />) },
          { k: 'currency', label: 'Currency', type: 'select', options: CURRENCIES }, { k: 'entity_code', label: 'Billing entity', type: 'select', options: ENTITIES }]}
        onSubmit={async (v) => { const p = await act(() => api.post('/projects', v), 'Project created'); setShow(false); nav(`/projects/${p.id}`) }} />}
    </>
  )
}

export function NewSowModal({ project, onClose }) {
  const [templates] = useLoad('/sow-templates')
  const nav = useNavigate()
  const act = useAction()
  const tpls = (templates || []).filter((t) => t.active && (!t.account_id || t.account_id === project.account_id))
  const signed = (project.sows || []).filter((s) => s.status === 'Signed' || s.sow_type === 'New')
  return (
    <FormModal title={`New SOW for ${project.code}`} submitLabel="Create SOW" onClose={onClose}
      initial={{ title: project.name, value: undefined, kind: 'new' }}
      fields={[
        { k: 'kind', label: 'SOW type', type: 'select', options: [{ v: 'new', l: 'New SOW (from template)' }, { v: 'ext', l: 'Extension of an existing SOW' }] },
        { k: 'template_id', label: 'Template', type: 'select', num: true, options: opts(tpls, (t) => `${t.name}${t.account ? ' (client template)' : ''} · ${t.billing_model}`), help: 'For extensions, leave empty to copy the parent SOW text' },
        { k: 'parent_sow_id', label: 'Parent SOW (extensions only)', type: 'select', num: true, options: opts(signed, 'number') },
        { k: 'title', label: 'Title', required: true, full: true },
        { k: 'value', label: `Value (${project.currency})`, type: 'number' },
        { k: 'billing_model', label: 'Billing model', type: 'select', options: ['Time & Material', 'Fixed Price', 'Milestone', 'Retainer'].map((x) => ({ v: x, l: x })), help: 'Defaults from the template' },
        { k: 'start_date', label: 'Start', type: 'date' }, { k: 'end_date', label: 'End', type: 'date' },
      ]}
      onSubmit={async (v) => {
        const body = { ...v, project_id: project.id }
        if (v.kind !== 'ext') delete body.parent_sow_id
        const s = await act(() => api.post('/sows', body), 'SOW created from template')
        nav(`/sows/${s.id}`)
      }} />
  )
}

export function ProjectDetail() {
  const { id } = useParams()
  const [p, reload] = useLoad(`/projects/${id}`)
  const [users] = useLoad('/users')
  const [show, setShow] = useState(null)
  const [ob, reloadOb] = useLoad(`/projects/${id}/onboarding`)
  const act = useAction()
  const nav = useNavigate()
  const { cfg, user } = useApp()
  if (!p) return <div className="empty">Loading…</div>
  return (
    <>
      <div className="page-head">
        <div><p><Link to="/projects">Projects</Link> / {p.account}</p><h1>{p.code} · {p.name}</h1></div>
        <div className="row"><button onClick={() => setShow('edit')}>Edit</button><button className="primary" onClick={() => setShow('sow')}>New SOW</button></div>
      </div>
      <div className="card" style={{ marginBottom: 16 }}>
        <div className="meta">
          <div><span>Status</span><b><Badge s={p.status} /></b></div><div><span>Account</span><b>{p.account}</b></div>
          <div><span>Project manager</span><b>{p.pm || '—'}</b></div><div><span>Billing entity</span><b>{p.entity_code}</b></div>
          <div><span>Currency</span><b>{p.currency}</b></div><div><span>Term</span><b>{fmt.date(p.start_date)} – {fmt.date(p.end_date)}</b></div>
          <div><span>Service line</span><b>{p.service_line || '—'}</b></div>
        </div>
      </div>
      {ob && (
        <div className="card" style={{ marginBottom: 16 }}>
          <div className="row" style={{ justifyContent: 'space-between', marginBottom: 8 }}>
            <h2 style={{ margin: 0 }}>Onboarding</h2>
            {ob.ready_for_billing ? <Badge s="Ready for billing" tone="green" /> : <span className="muted small">{ob.done} of {ob.total} done</span>}
          </div>
          <div className="progress"><i style={{ width: `${(ob.done / ob.total) * 100}%` }} /></div>
          <div className="checklist">
            {ob.tasks.map((t) => (
              <label key={t.id} className={`check ${t.done ? 'done' : ''}`} title={t.auto ? 'Ticked automatically from project data' : ''}>
                <input type="checkbox" checked={t.done} disabled={t.auto || user.role !== 'pmo' && user.role !== 'admin'}
                  onChange={async (e) => { await act(() => api.post(`/projects/${id}/onboarding/${t.id}`, { done: e.target.checked })); reloadOb() }} />
                <span>{t.title}</span>{t.auto && <span className="badge">auto</span>}
              </label>
            ))}
          </div>
        </div>
      )}
      <div className="card flush" style={{ marginBottom: 16 }}>
        <h2>Statements of work</h2>
        <Table rows={p.sows} empty="No SOW yet. Create one from a template." onRow={(s) => nav(`/sows/${s.id}`)} cols={[
          { h: 'Number', r: (s) => <b>{s.number}</b> }, { h: 'Title', k: 'title' }, { h: 'Type', r: (s) => s.sow_type + (s.parent_number ? ` of ${s.parent_number}` : '') },
          { h: 'Billing', k: 'billing_model' }, { h: 'Value', n: 1, r: (s) => fmt.money(s.value, s.currency) },
          { h: 'Status', r: (s) => <Badge s={s.status} /> }, { h: 'PO', r: (s) => s.po_status ? <Badge s={s.po_status} /> : '—' },
        ]} />
      </div>
      {p.invoices && <div className="card flush">
        <h2>Invoices</h2>
        <Table rows={p.invoices} cols={[{ h: 'Number', r: (i) => i.number || 'Draft' }, { h: 'Kind', k: 'kind' }, { h: 'Period', k: 'period' },
          { h: 'Total', n: 1, r: (i) => fmt.money(i.total, i.currency) }, { h: 'Status', r: (i) => <Badge s={i.status} /> }]} />
      </div>}
      {show === 'sow' && <NewSowModal project={p} onClose={() => setShow(null)} />}
      {show === 'edit' && <FormModal title="Edit project" initial={p} onClose={() => setShow(null)}
        fields={[{ k: 'name', label: 'Name', full: true }, { k: 'pm_id', label: 'Project manager', type: 'select', num: true, options: opts(users?.filter((u) => u.role === 'pmo')) },
          { k: 'status', label: 'Status', type: 'select', options: ['Initiated', 'Active', 'On Hold', 'Closed'].map((x) => ({ v: x, l: x })) },
          { k: 'service_line', label: 'Service line', type: 'select', options: cfg.service_lines.map((x) => ({ v: x, l: x })) },
          { k: 'entity_code', label: 'Billing entity', type: 'select', options: ENTITIES }, { k: 'currency', label: 'Currency', type: 'select', options: CURRENCIES },
          { k: 'start_date', label: 'Start', type: 'date' }, { k: 'end_date', label: 'End', type: 'date' }]}
        onSubmit={async (v) => { await act(() => api.put(`/projects/${id}`, v), 'Saved'); setShow(null); reload() }} />}
    </>
  )
}
