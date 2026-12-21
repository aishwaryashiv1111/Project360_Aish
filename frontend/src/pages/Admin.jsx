import { useState } from 'react'
import { api, fmt } from '../api'
import { hasRole } from '../roles'
import { Badge, CURRENCIES, FormModal, Modal, Table, Tabs, opts, useAction, useApp, useLoad } from '../components/ui'

const ROLES = ['admin', 'sales', 'pmo', 'finance', 'management'].map((r) => ({ v: r, l: r }))
const TITLES = ['Administrator', 'CFO', 'Account Head', 'Sales Director', 'SOW Lead', 'PMO Lead', 'PMO Head', 'Finance Manager'].map((t) => ({ v: t, l: t }))

function CrudTab({ path, cols, fields, title, initial = {} }) {
  const [rows, reload] = useLoad(path)
  const [edit, setEdit] = useState(null)
  const act = useAction()
  return (
    <>
      <div className="row" style={{ justifyContent: 'flex-end', marginBottom: 12 }}><button className="primary" onClick={() => setEdit('new')}>Add {title}</button></div>
      <div className="card flush"><Table rows={rows} onRow={(r) => setEdit(r)} cols={cols} /></div>
      {edit && <FormModal title={edit === 'new' ? `Add ${title}` : `Edit ${title}`} fields={fields} initial={edit === 'new' ? initial : edit} onClose={() => setEdit(null)}
        onSubmit={async (v) => { await act(() => (edit === 'new' ? api.post(path, v) : api.put(`${path}/${edit.id}`, v)), 'Saved'); setEdit(null); reload() }} />}
    </>
  )
}

export default function Admin() {
  const { user } = useApp()
  const [tab, setTab] = useState('Rate card')
  const { cfg } = useApp()
  const tabs = ['Rate card', 'Employees', 'Billing entities & tax', 'FX rates', ...(hasRole(user, 'admin', 'finance', 'management', 'pmo') ? ['Budgets'] : []), ...(cfg.features?.follow_ups ? ['Follow-up rules'] : []), ...(cfg.features?.conversations ? ['WhatsApp templates'] : []), ...(hasRole(user, 'admin', 'pmo') ? ['Client names'] : []), ...(hasRole(user, 'admin') ? ['Users'] : []), ...(hasRole(user, 'admin', 'finance') ? ['Audit log'] : [])]
  return (
    <>
      <div className="page-head"><div><h1>Admin</h1><p>Reference data used across CRM, PMO and Finance.</p></div></div>
      <Tabs tabs={tabs} on={tab} set={setTab} />
      {tab === 'Rate card' && <RateCardTab />}
      {tab === 'Employees' && <CrudTab path="/employees" title="employee" initial={{ location: 'India', cost_currency: 'GBP', active: true }}
        cols={[{ h: 'Code', k: 'emp_code' }, { h: 'Name', k: 'name' }, { h: 'Designation', k: 'designation' }, { h: 'Location', k: 'location' },
          { h: 'Type', r: (e) => e.employment_type || 'Employee' }, { h: 'Cost / day', n: 1, r: (e) => (e.cost_rate_day === undefined ? '—' : fmt.money(e.cost_rate_day, e.cost_currency)) }, { h: 'Status', r: (e) => <Badge s={e.active ? 'Active' : 'Inactive'} tone={e.active ? 'green' : ''} /> }]}
        fields={[{ k: 'emp_code', label: 'Employee ID', required: true }, { k: 'name', label: 'Name', required: true }, { k: 'email', label: 'Email' }, { k: 'designation', label: 'Designation' },
          { k: 'location', label: 'Location', type: 'select', options: ['India', 'UK', 'USA', 'UAE'].map((x) => ({ v: x, l: x })) }, { k: 'cost_rate_day', label: 'Cost / day', type: 'number' },
          { k: 'cost_currency', label: 'Cost currency', type: 'select', options: CURRENCIES }, { k: 'zoho_id', label: 'Zoho People id' },
          { k: 'employment_type', label: 'Type', type: 'select', options: [{ v: 'Employee', l: 'Employee' }, { v: 'Contractor', l: 'Contractor' }] },
          { k: 'active', label: 'Active', type: 'checkbox' }]} />}
      {tab === 'Billing entities & tax' && <CrudTab path="/admin/entities" title="entity"
        cols={[{ h: 'Code', k: 'code' }, { h: 'Name', k: 'name' }, { h: 'Currency', k: 'currency' }, { h: 'Tax', r: (e) => `${e.tax_name} ${e.tax_rate}%` },
          { h: 'Invoices issued in', r: (e) => ({ zoho_books: 'Zoho Books', xero: 'Xero' }[e.accounting_system] || 'Project 360') },
          { h: 'Terms', n: 1, r: (e) => `${e.payment_terms_days} d` }]}
        fields={[{ k: 'code', label: 'Code', required: true }, { k: 'name', label: 'Legal name', required: true }, { k: 'currency', label: 'Currency', type: 'select', options: CURRENCIES },
          { k: 'tax_name', label: 'Tax name' }, { k: 'tax_rate', label: 'Tax rate %', type: 'number' }, { k: 'invoice_prefix', label: 'Invoice prefix' },
          { k: 'next_invoice_no', label: 'Next invoice number (only if no accounting system)', type: 'number' }, { k: 'payment_terms_days', label: 'Payment terms (days)', type: 'number' },
          { k: 'accounting_system', label: 'Accounting system', type: 'select', options: [{ v: 'zoho_books', l: 'Zoho Books' }, { v: 'xero', l: 'Xero' }, { v: 'none', l: 'None (Project 360 numbers)' }] },
          { k: 'accounting_tax_code', label: 'Tax code', help: 'Zoho Books tax_id, or Xero TaxType (e.g. OUTPUT2 = UK 20% VAT)' },
          { k: 'accounting_account_code', label: 'Xero sales account code', placeholder: '200' },
          { k: 'accounting_org_id', label: 'Zoho Books organization id / Xero tenant id', placeholder: 'used for the nightly P&L pull' }]} />}
      {tab === 'FX rates' && <CrudTab path="/admin/fx-rates" title="FX rate"
        cols={[{ h: 'Currency', k: 'currency' }, { h: 'Rate to reporting currency', n: 1, k: 'rate_to_reporting' }, { h: 'Updated', r: (r) => fmt.date(r.created_at) }]}
        fields={[{ k: 'currency', label: 'Currency', required: true }, { k: 'rate_to_reporting', label: '1 unit = x GBP', type: 'number', required: true }]} />}
      {tab === 'Users' && <CrudTab path="/users" title="user" initial={{ role: 'pmo' }}
        cols={[{ h: 'Name', k: 'name' }, { h: 'Email', k: 'email' }, { h: 'Role', k: 'role' }, { h: 'Title', k: 'title' }, { h: 'Phone (dialer)', k: 'phone' }, { h: 'Status', r: (u) => <Badge s={u.active ? 'Active' : 'Disabled'} tone={u.active ? 'green' : 'red'} /> }]}
        fields={[{ k: 'name', label: 'Name', required: true }, { k: 'email', label: 'Email', type: 'email', required: true }, { k: 'role', label: 'Role', type: 'select', options: ROLES },
          { k: 'title', label: 'Title (drives reconciliation sign-off)', type: 'select', options: TITLES }, { k: 'password', label: 'Password (set / reset)', type: 'password' },
          { k: 'phone', label: 'Phone for the dialer (rings first)', placeholder: '+91 98xxxxxxxx' },
          { k: 'active', label: 'Active', type: 'checkbox' }]} />}
      {tab === 'Budgets' && <>
        <p className="muted">Monthly revenue and cost budget per service line, in the reporting currency. Compared with actuals in Reports → Budget vs actual.</p>
        <CrudTab path="/budgets" title="budget line" initial={{ year: new Date().getFullYear(), month: new Date().getMonth() + 1 }}
          cols={[{ h: 'Year', k: 'year' }, { h: 'Month', k: 'month' }, { h: 'Service line', k: 'service_line' }, { h: 'Revenue', n: 1, r: (b) => fmt.money(b.revenue) }, { h: 'Cost', n: 1, r: (b) => fmt.money(b.cost) }]}
          fields={[{ k: 'year', label: 'Year', type: 'number', required: true }, { k: 'month', label: 'Month (1-12)', type: 'number', required: true },
            { k: 'service_line', label: 'Service line', type: 'select', required: true, options: cfg.service_lines.map((x) => ({ v: x, l: x })) },
            { k: 'revenue', label: 'Revenue budget', type: 'number' }, { k: 'cost', label: 'Cost budget', type: 'number' }]} /></>}
      {tab === 'Follow-up rules' && <>
        <p className="muted">Custom cadence: when a deal enters a stage, a follow-up is created for its Account Head after the set number of days, optionally repeating until the deal closes. Use <span className="mono">{'{deal}'}</span> in the title.</p>
        <CrudTab path="/follow-up-rules" title="rule" initial={{ stage: 'Proposal', days_after: 2, channel: 'Call', active: true }}
          cols={[{ h: 'When a deal enters', k: 'stage' }, { h: 'After', n: 1, r: (r) => `${r.days_after} d` }, { h: 'Channel', k: 'channel' }, { h: 'Follow-up', k: 'title' },
            { h: 'Repeat', r: (r) => r.repeat_every_days ? `every ${r.repeat_every_days} d` : '—' }, { h: 'Status', r: (r) => <Badge s={r.active ? 'Active' : 'Off'} tone={r.active ? 'green' : ''} /> }]}
          fields={[{ k: 'stage', label: 'Stage', type: 'select', options: ['Qualification', 'Needs Analysis', 'Proposal', 'Negotiation', 'Closed-Won', 'Closed-Lost'].map((x) => ({ v: x, l: x })) },
            { k: 'days_after', label: 'Days after', type: 'number' }, { k: 'channel', label: 'Channel', type: 'select', options: ['Call', 'WhatsApp', 'Meeting', 'Email', 'Task'].map((x) => ({ v: x, l: x })) },
            { k: 'repeat_every_days', label: 'Repeat every (days, optional)', type: 'number' }, { k: 'title', label: 'Follow-up title', full: true, required: true }, { k: 'active', label: 'Active', type: 'checkbox' }]} /></>}
      {tab === 'WhatsApp templates' && <>
        <p className="muted">WhatsApp only allows approved templates to start a conversation (or after 24 hours of silence). Create and get each template approved in Meta WhatsApp Manager first, then add it here with the same name and language.</p>
        <CrudTab path="/whatsapp/templates" title="template" initial={{ language: 'en', params: 0, active: true }}
          cols={[{ h: 'Name', r: (t) => <span className="mono">{t.name}</span> }, { h: 'Language', k: 'language' }, { h: 'Text', k: 'body' }, { h: 'Variables', n: 1, k: 'params' },
            { h: 'Status', r: (t) => <Badge s={t.active ? 'Active' : 'Off'} tone={t.active ? 'green' : ''} /> }]}
          fields={[{ k: 'name', label: 'Template name (as in Meta)', required: true }, { k: 'language', label: 'Language code', placeholder: 'en, en_US, en_GB' },
            { k: 'body', label: 'Body text (use {{1}}, {{2}} for variables)', type: 'textarea', full: true, required: true }, { k: 'params', label: 'Number of variables', type: 'number' },
            { k: 'active', label: 'Active', type: 'checkbox' }]} /></>}
      {tab === 'Client names' && <ClientNames />}
      {tab === 'Audit log' && <AuditLog />}
    </>
  )
}

function AuditLog() {
  const [rows] = useLoad('/admin/audit?limit=300')
  return <div className="card flush"><Table rows={rows} cols={[{ h: 'When', r: (a) => new Date(a.created_at).toLocaleString('en-GB') }, { h: 'User', k: 'user' },
    { h: 'Action', k: 'action' }, { h: 'Entity', r: (a) => `${a.entity}${a.entity_id ? ` #${a.entity_id}` : ''}` }, { h: 'Detail', r: (a) => <span className="mono small">{JSON.stringify(a.detail).slice(0, 120)}</span> }]} /></div>
}


function ClientNames() {
  const [accounts] = useLoad('/crm/accounts')
  return <>
    <p className="muted">Client names used in Zoho People and Zoho Analytics timesheets (for example Vodafone Group or Vodafone VOIS) and the account each one belongs to.
      The job-code map and timesheet matching use them. The account itself is not changed.</p>
    <CrudTab path="/client-aliases" title="client name"
      cols={[{ h: 'Client name in timesheets', k: 'alias' }, { h: 'Account', k: 'account' }, { h: 'Added', r: (a) => fmt.date(a.created_at) }]}
      fields={[{ k: 'alias', label: 'Client name as in the timesheets', required: true }, { k: 'account_id', label: 'Account', type: 'select', num: true, required: true, options: opts(accounts) }]} />
  </>
}

const LOCATIONS = ['UK', 'India', 'Onshore', 'Offshore'].map((x) => ({ v: x, l: x }))

function RateCardTab() {
  const { user } = useApp()
  const act = useAction()
  const [rep, setRep] = useState(null)
  const [n, setN] = useState(0) // remounts the table after an upload
  const canUpload = ['admin', 'finance', 'pmo'].includes(user.role)
  const pick = async (e) => {
    const f = e.target.files[0]; e.target.value = ''; if (!f) return
    const r = await act(() => api.upload('/rate-cards/upload', f)); if (!r) return
    setRep(r); setN((x) => x + 1)
  }
  return <>
    {canUpload && <div className="row" style={{ justifyContent: 'space-between', marginBottom: 12 }}>
      <span className="muted small">Upload columns: Class, Role, Location, Currency, Day Rate, Valid From, Valid To. Uploading again updates the same rows.
        The file has no day cost: add it to new rows here.</span>
      <label className="btn">Upload rate card<input type="file" accept=".xlsx,.xlsm,.csv" hidden onChange={pick} /></label>
    </div>}
    <CrudTab key={n} path="/rate-cards" title="rate" initial={{ currency: 'GBP', location: 'UK' }}
      cols={[{ h: 'Class', r: (r) => r.grade || '—' }, { h: 'Role', k: 'role' }, { h: 'Location', k: 'location' }, { h: 'Currency', k: 'currency' }, { h: 'Bill / day', n: 1, k: 'bill_rate_day' },
        { h: 'Cost / day', n: 1, r: (r) => (r.cost_rate_day === undefined ? '—' : r.cost_rate_day ? r.cost_rate_day : <span className="badge amber">not set</span>) },
        { h: 'Margin', n: 1, r: (r) => (!r.cost_rate_day ? '—' : fmt.pct(((r.bill_rate_day - r.cost_rate_day) / r.bill_rate_day) * 100)) },
        { h: 'Valid', r: (r) => (r.valid_from || r.valid_to ? `${fmt.date(r.valid_from) || '…'} – ${fmt.date(r.valid_to) || '…'}` : 'Always') }]}
      fields={[{ k: 'grade', label: 'Class' }, { k: 'role', label: 'Role', required: true }, { k: 'location', label: 'Location', type: 'select', options: LOCATIONS },
        { k: 'currency', label: 'Currency', type: 'select', options: CURRENCIES }, { k: 'bill_rate_day', label: 'Bill rate / day', type: 'number', required: true },
        { k: 'cost_rate_day', label: 'Cost rate / day', type: 'number', required: true },
        { k: 'valid_from', label: 'Valid from', type: 'date' }, { k: 'valid_to', label: 'Valid to', type: 'date' }]} />
    {rep && <Modal title="Rate card uploaded" onClose={() => setRep(null)}>
      <p className="small">{rep.rows} rows read · {rep.created} created · {rep.updated} updated · {rep.unchanged} unchanged · {rep.skipped.length} skipped
        {rep.cost_not_set > 0 && <> · {rep.cost_not_set} with no day cost yet</>}</p>
      {rep.skipped.length > 0 && <Table rows={rep.skipped} cols={[{ h: 'Row', n: 1, k: 'row' }, { h: 'Reason', k: 'reason' }]} />}
      <div className="modal-actions"><button className="primary" onClick={() => setRep(null)}>Close</button></div>
    </Modal>}
  </>
}
