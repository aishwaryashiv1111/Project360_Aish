import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, fmt } from '../api'
import { Badge, ENTITIES, FormModal, Modal, Table, opts, useAction, useApp, useLoad } from '../components/ui'
import { CallButton, WhatsAppButton } from '../components/Comms'
import { BillToCompanies } from '../components/ClientOutputs'

const FINANCE_FIELDS = [
  { k: 'bu_id', label: 'Finance BU ID', placeholder: 'e.g. BU901' }, { k: 'short_code', label: 'Short code', placeholder: 'e.g. VF' },
  { k: 'invoice_prefix', label: 'Invoice prefix', placeholder: 'e.g. VF' },
  { k: 'invoice_number_format', label: 'Invoice number format', placeholder: '{prefix}{yyyy}{mm}{dd}{seq:2}',
    help: 'Tokens: {prefix} {yyyy} {yy} {mm} {dd} (service period end) {seq:2} {run:5}. Empty = Books / Xero numbering' },
  { k: 'invoice_needs_client_confirmation', label: 'Invoice needs client confirmation', type: 'checkbox', full: true,
    help: 'The month’s T&M invoice stays in Draft until the client confirms that month’s timesheet pack' },
]

const CONTACT_FIELDS = [{ k: 'name', label: 'Name', required: true }, { k: 'title', label: 'Title' }, { k: 'email', label: 'Email', type: 'email' },
  { k: 'phone', label: 'Phone (with country code)', placeholder: '+44 7700 900123' },
  { k: 'whatsapp_opt_in', label: 'Has agreed to receive WhatsApp messages', type: 'checkbox' },
  { k: 'do_not_record', label: 'Do not record calls with this contact', type: 'checkbox' }]

export function accountFields(users) {
  return [
    { k: 'name', label: 'Account name', required: true, full: true },
    { k: 'industry', label: 'Industry' }, { k: 'country', label: 'Country' },
    { k: 'website', label: 'Website' },
    { k: 'account_head_id', label: 'Account Head', type: 'select', num: true, options: opts(users?.filter((u) => ['sales', 'admin'].includes(u.role))) },
    { k: 'entity_code', label: 'Billing entity', type: 'select', options: ENTITIES },
    { k: 'procurement_system', label: 'Client procurement system', placeholder: 'e.g. SAP Fieldglass + Ariba' },
  ]
}

export function Accounts() {
  const [rows, reload] = useLoad('/crm/accounts')
  const [users] = useLoad('/users')
  const [show, setShow] = useState(null)
  const act = useAction()
  const nav = useNavigate()
  const { cfg } = useApp()
  const zoho = cfg.crm_source === 'zoho_crm'
  return (
    <>
      <div className="page-head">
        <div><h1>Accounts</h1><p>{zoho ? 'Clients and their contacts, mirrored from Zoho CRM (read-only). Billing entity and procurement details are kept here.' : 'Clients and prospects.'}</p></div>
        <div className="row">{zoho ? <button onClick={async () => { await act(() => api.post('/integrations/zoho-crm/sync'), 'Synced from Zoho CRM'); reload() }}>Sync from Zoho CRM</button>
          : <><button onClick={() => setShow('import')}>Import from Zoho CRM</button><button className="primary" onClick={() => setShow('new')}>New account</button></>}</div>
      </div>
      <div className="card flush">
        <Table rows={rows} onRow={(r) => nav(`/accounts/${r.id}`)} cols={[
          { h: 'Account', r: (a) => <b>{a.name}</b> }, { h: 'Industry', k: 'industry' }, { h: 'Country', k: 'country' },
          { h: 'Account Head', k: 'account_head' }, { h: 'Entity', k: 'entity_code' }, { h: 'Procurement', k: 'procurement_system' },
          { h: 'Open deals', n: 1, k: 'open_deals' }, { h: 'Projects', n: 1, k: 'projects' },
        ]} />
      </div>
      {show === 'new' && <FormModal title="New account" fields={accountFields(users)} initial={{ entity_code: 'UK' }} onClose={() => setShow(null)}
        onSubmit={async (v) => { await act(() => api.post('/crm/accounts', v), 'Account created'); setShow(null); reload() }} />}
      {show === 'import' && <ZohoImport onClose={() => { setShow(null); reload() }} />}
    </>
  )
}

export function ZohoImport({ onClose }) {
  const [kind, setKind] = useState('accounts')
  const [file, setFile] = useState(null)
  const [handoff, setHandoff] = useState(false)
  const [res, setRes] = useState(null)
  const act = useAction()
  return (
    <Modal title="Migrate from Zoho CRM" onClose={onClose}>
      <div className="alert info">In Zoho CRM use <b>Setup → Data Administration → Export</b> and export Accounts, Contacts and Deals as CSV.
        Import in that order. Re-importing updates records matched by Zoho Record Id.</div>
      <div className="form">
        <label className="f">Module<select value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="accounts">Accounts</option><option value="contacts">Contacts</option><option value="deals">Deals</option></select></label>
        <label className="f">CSV file<input type="file" accept=".csv" onChange={(e) => setFile(e.target.files[0])} /></label>
        {kind === 'deals' && <label className="f full row" style={{ display: 'flex' }}>
          <input type="checkbox" style={{ width: 'auto' }} checked={handoff} onChange={(e) => setHandoff(e.target.checked)} />
          Create PMO intakes for imported Closed-Won deals (leave off for historical deals)</label>}
      </div>
      {res && <div className="alert ok" style={{ marginTop: 14 }}>{res.rows} rows · {res.created} created · {res.updated} updated · {res.skipped} skipped
        {res.errors.length > 0 && <div>Errors: {res.errors.map((e) => `row ${e.row}: ${e.error}`).join('; ')}</div>}</div>}
      <div className="modal-actions">
        <button onClick={onClose}>Done</button>
        <button className="primary" disabled={!file} onClick={async () => setRes(await act(() => api.upload(`/crm/import/zoho?kind=${kind}&trigger_handoff=${handoff}`, file), 'Import finished'))}>Import</button>
      </div>
    </Modal>
  )
}

export function AccountDetail() {
  const { id } = useParams()
  const [a, reload] = useLoad(`/crm/accounts/${id}`)
  const [users] = useLoad('/users')
  const [show, setShow] = useState(null)
  const act = useAction()
  const { cfg, user } = useApp()
  const zoho = cfg.crm_source === 'zoho_crm'
  const convOn = !!cfg.features?.conversations
  const contactFields = convOn ? CONTACT_FIELDS : CONTACT_FIELDS.filter((f) => !['whatsapp_opt_in', 'do_not_record'].includes(f.k))
  if (!a) return <div className="empty">Loading…</div>
  return (
    <>
      <div className="page-head">
        <div><p><Link to="/accounts">Accounts</Link></p><h1>{a.name}</h1><p>{a.industry} · {a.country} · entity {a.entity_code}</p></div>
        <div className="row"><button onClick={() => setShow('edit')}>{zoho ? 'Billing settings' : 'Edit'}</button>
          {!zoho && <><button onClick={() => setShow('contact')}>Add contact</button><Link to={`/deals?new=${a.id}`}><button className="primary">New deal</button></Link></>}</div>
      </div>
      <div className="grid g2">
        <div className="card flush"><h2>Deals</h2>
          <Table rows={a.deals} cols={[{ h: 'Deal', r: (d) => <Link to={`/deals/${d.id}`}>{d.name}</Link> }, { h: 'Stage', r: (d) => <Badge s={d.stage} /> },
            { h: 'Value', n: 1, r: (d) => fmt.money(d.amount, d.currency) }]} /></div>
        <div className="card flush"><h2>Projects</h2>
          <Table rows={a.projects} cols={[{ h: 'Code', r: (p) => <Link to={`/projects/${p.id}`}>{p.code}</Link> }, { h: 'Name', k: 'name' },
            { h: 'Status', r: (p) => <Badge s={p.status} /> }]} /></div>
        <div className="card flush"><h2>Contacts</h2>
          <Table rows={a.contacts} cols={[{ h: 'Name', r: (c) => <>{c.name}<div className="small muted">{c.title}</div></> }, { h: 'Phone / email', r: (c) => <>{c.phone || '—'}<div className="small muted">{c.email}</div></> },
            ...(convOn ? [{ h: 'Consent', r: (c) => <>{c.whatsapp_opt_in && <Badge s="WhatsApp opt-in" tone="teal" />} {c.do_not_record && <Badge s="No recording" tone="amber" />}</> }] : []),
            { h: '', r: (c) => <div className="row" style={{ justifyContent: 'flex-end' }}>{convOn && <><CallButton contact={c} small /><WhatsAppButton contact={c} small /></>}
              {(!zoho || convOn) && <button className="sm" onClick={() => setShow(c)}>{zoho ? 'Consent' : 'Edit'}</button>}
              {!zoho && <button className="sm danger" onClick={async () => { await act(() => api.del(`/crm/contacts/${c.id}`), 'Removed'); reload() }}>Remove</button>}</div> }]} /></div>
        <div className="card"><h2>Commercial setup</h2>
          <div className="meta"><div><span>Procurement</span><b>{a.procurement_system || '—'}</b></div><div><span>Website</span><b>{a.website || '—'}</b></div>
            <div><span>Zoho CRM id</span><b>{a.zoho_id || '—'}</b></div>
            <div><span>BU ID</span><b>{a.bu_id || '—'}</b></div><div><span>Short code</span><b>{a.short_code || '—'}</b></div>
            <div><span>Invoice numbering</span><b className="mono">{a.invoice_prefix ? `${a.invoice_prefix} · ${a.invoice_number_format || ''}` : 'Books / Xero numbering'}</b></div>
            <div><span>Invoice needs client confirmation</span><b>{a.invoice_needs_client_confirmation ? 'Yes' : 'No'}</b></div></div></div>
      </div>
      <BillToCompanies accountId={a.id} canEdit={['finance', 'pmo', 'admin'].includes(user.role)} />
      {show === 'edit' && <FormModal title={zoho ? 'Billing settings (Project 360 only)' : 'Edit account'} initial={a} onClose={() => setShow(null)}
        fields={[...(zoho ? accountFields(users).filter((f) => ['entity_code', 'procurement_system'].includes(f.k)) : accountFields(users)), ...FINANCE_FIELDS]}
        onSubmit={async (v) => { await act(() => api.put(`/crm/accounts/${id}`, v), 'Saved'); setShow(null); reload() }} />}
      {show === 'contact' && <FormModal title="Add contact" onClose={() => setShow(null)} fields={contactFields}
        onSubmit={async (v) => { await act(() => api.post('/crm/contacts', { ...v, account_id: a.id }), 'Contact added'); setShow(null); reload() }} />}
      {show && typeof show === 'object' && <FormModal title={zoho ? `Consent: ${show.name}` : `Edit contact: ${show.name}`} initial={show} onClose={() => setShow(null)}
        fields={zoho ? CONTACT_FIELDS.filter((f) => ['whatsapp_opt_in', 'do_not_record'].includes(f.k)) : contactFields}
        onSubmit={async (v) => { await act(() => api.put(`/crm/contacts/${show.id}`, v), 'Contact saved'); setShow(null); reload() }} />}
    </>
  )
}
