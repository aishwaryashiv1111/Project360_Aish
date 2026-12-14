// Client and finance outputs: SOW tracker fields, client timesheet pack (e.g. Vodafone TRE), invoice register, bill-to companies.
import { useState } from 'react'
import { api, fmt, lastMonth } from '../api'
import { Badge, FormModal, Modal, Table, opts, useAction, useApp, useLoad } from './ui'

const ROUTES = ['Fieldglass', 'Ariba', 'Oracle', 'Email', 'Intermediary', 'Direct'].map((x) => ({ v: x, l: x }))
const TAX = { standard: 'Standard (entity VAT/GST)', zero_rated: 'Zero rated', reverse_charge: 'Reverse charge (no VAT)', exempt: 'Exempt', outside_scope: 'Outside scope' }

export function SowTrackerCard({ s, reload }) {
  const [users] = useLoad('/users')
  const [billTo] = useLoad(`/bill-to-companies`)
  const [edit, setEdit] = useState(false)
  const [note, setNote] = useState(false)
  const [month, setMonth] = useState(lastMonth())
  const act = useAction()
  const companies = (billTo || []).filter((b) => b.account_id === s.account_id && b.active !== false)
  const na = (d, fg) => (d ? fmt.date(d) : fg ? '—' : 'N/A')
  const fg = s.procurement_route === 'Fieldglass'
  return (
    <div className="card" style={{ marginBottom: 16 }}>
      <div className="row" style={{ justifyContent: 'space-between', marginBottom: 10 }}>
        <h2 style={{ margin: 0 }}>Client SOW tracker</h2>
        <div className="row">
          <button className="sm" onClick={() => setNote(true)}>+ Status update</button>
          <button className="sm" onClick={() => setEdit(true)}>Edit tracker fields</button>
        </div>
      </div>
      <div className="meta">
        <div><span>Client division</span><b>{s.client_division || '—'}</b></div><div><span>Financial year</span><b>{s.fy || '—'}</b></div>
        <div><span>Procurement route</span><b>{s.procurement_route || '—'}</b></div><div><span>Client ref (FF / RICOH / bid)</span><b style={{ whiteSpace: 'pre-line' }}>{s.client_ref || 'N/A'}</b></div>
        <div><span>Client manager</span><b>{s.client_manager || '—'}</b></div><div><span>Client PO SPOC</span><b>{s.client_po_contact || '—'}</b></div>
        <div><span>Sandhata SPOC</span><b>{s.spoc_name || '—'}</b></div><div><span>Bill to</span><b>{s.bill_to_name || s.account}</b></div>
        <div><span>Sent to client</span><b>{fmt.date(s.sent_on)}</b></div>
        <div><span>FF raised / review</span><b>{na(s.portal_raised_on, fg)} / {na(s.portal_reviewed_on, fg)}</b></div>
        <div><span>FF accept / approval</span><b>{na(s.portal_accepted_on, fg)} / {na(s.portal_approved_on, fg)}</b></div>
        <div><span>Tracker status</span><b>{s.tracker_status || (s.po_number ? 'Closed' : 'Open')}{!s.tracker_status && <span className="muted small"> (from PO)</span>}</b></div>
        <div><span>Billing</span><b>{s.cap_by_milestone ? 'T&M capped at monthly milestone' : s.billing_model}</b></div>
      </div>
      {(s.status_notes || []).length > 0 && (
        <div style={{ marginTop: 12 }}>
          <h3>Status updates</h3>
          {[...s.status_notes].reverse().map((n, i) => <div key={i} className="small"><b>{fmt.date(n.on)}</b> · {n.text} <span className="muted">({n.by})</span></div>)}
        </div>
      )}
      <div className="row" style={{ marginTop: 14, gap: 8, alignItems: 'center' }}>
        <b className="small">Client timesheet pack</b>
        <input type="month" value={month} onChange={(e) => setMonth(e.target.value)} style={{ width: 160 }} />
        <button className="sm primary" onClick={() => api.download(`/exports/timesheet-pack.xlsx?sow_id=${s.id}&month=${month}`, `${s.number}_timesheet_pack_${month}.xlsx`)}>
          Download pack (.xlsx)
        </button>
        <span className="muted small">Budget Summary, Summary and Detailed timesheet, as the client's TRE workbook</span>
      </div>
      <PackConfirmations s={s} month={month} />
      {edit && <FormModal title="Client SOW tracker fields" wide onClose={() => setEdit(false)} initial={s}
        fields={[
          { k: 'client_division', label: 'Client division (SOW column)', placeholder: 'e.g. VF-UK, VF-VOIS, VF-GROUP' },
          { k: 'procurement_route', label: 'Procurement route', type: 'select', options: ROUTES },
          { k: 'client_ref', label: 'FF number / RICOH ref / bid ID', type: 'textarea', help: 'One per line' },
          { k: 'fy_label', label: 'Financial year', placeholder: s.fy, help: 'Leave empty to work it out from the dates' },
          { k: 'client_manager', label: 'Client manager' }, { k: 'client_po_contact', label: 'Client PO SPOC' },
          { k: 'spoc_id', label: 'Sandhata SPOC', type: 'select', num: 1, options: opts(users) },
          { k: 'bill_to_id', label: 'Bill to', type: 'select', num: 1, options: opts(companies), help: 'Set up in the account’s billing settings' },
          { k: 'sent_on', label: 'Sent to client', type: 'date' },
          { k: 'portal_raised_on', label: 'FF raised', type: 'date' }, { k: 'portal_reviewed_on', label: 'FF review', type: 'date' },
          { k: 'portal_accepted_on', label: 'FF accept', type: 'date' }, { k: 'portal_approved_on', label: 'FF approval', type: 'date' },
          { k: 'tracker_status', label: 'Tracker status', type: 'select', placeholder: 'Work out from the PO', options: [{ v: 'Open', l: 'Open' }, { v: 'Closed', l: 'Closed' }] },
          { k: 'cap_by_milestone', label: 'Cap each month’s T&M invoice at that month’s milestone', type: 'checkbox', full: true },
        ]}
        onSubmit={async (v) => {
          const keys = ['client_division', 'procurement_route', 'client_ref', 'fy_label', 'client_manager', 'client_po_contact', 'spoc_id', 'bill_to_id',
            'sent_on', 'portal_raised_on', 'portal_reviewed_on', 'portal_accepted_on', 'portal_approved_on', 'tracker_status', 'cap_by_milestone']
          await act(() => api.put(`/sows/${s.id}/tracker`, Object.fromEntries(keys.map((k) => [k, v[k] ?? null]))), 'Tracker updated')
          setEdit(false); reload()
        }} />}
      {note && <FormModal title="Status update" onClose={() => setNote(false)} initial={{ on: new Date().toISOString().slice(0, 10) }}
        fields={[{ k: 'on', label: 'Date', type: 'date' }, { k: 'text', label: 'Update', type: 'textarea', full: true, required: true }]}
        onSubmit={async (v) => { await act(() => api.post(`/sows/${s.id}/status-notes`, v), 'Added'); setNote(false); reload() }} />}
    </div>
  )
}

// E09-S07: the pack is sent to the client for confirmation before the month's T&M invoice is submitted.
// A re-issue is a new version; only the latest version counts.
const PACK_TONE = { Sent: 'amber', Confirmed: 'green', 'Changes requested': 'red' }

export function PackConfirmations({ s, month }) {
  const { user } = useApp()
  const [rows, reload] = useLoad(`/sows/${s.id}/timesheet-pack/confirmations`)
  const [form, setForm] = useState(null) // { kind: 'send' | 'reissue' | 'reply', month, pack }
  const act = useAction()
  const canEdit = ['pmo', 'finance', 'admin'].includes(user?.role)
  const all = [...(rows || [])].reverse() // newest month and version first
  const sentThisMonth = all.some((p) => p.month === month)
  const today = new Date().toISOString().slice(0, 10)
  return (
    <div style={{ marginTop: 12 }}>
      <div className="row" style={{ justifyContent: 'space-between', alignItems: 'center' }}>
        <b className="small">Client confirmation of the pack</b>
        {canEdit && !sentThisMonth && <button className="sm" onClick={() => setForm({ kind: 'send', month })}>Mark {fmt.month(month)} sent</button>}
      </div>
      <Table rows={all} empty="No pack sent to the client yet" cols={[
        { h: 'Month', r: (p) => fmt.month(p.month) }, { h: 'Version', r: (p) => <>v{p.version}{!p.latest && <span className="muted small"> (replaced)</span>}</> },
        { h: 'Sent', r: (p) => <span className="small">{fmt.date(p.sent_on)} · {p.sent_by || '—'}<div className="muted">to {p.sent_to}</div></span> },
        { h: 'Status', r: (p) => <Badge s={p.status} tone={p.latest ? PACK_TONE[p.status] : ''} /> },
        { h: 'Reply', r: (p) => p.status === 'Sent' ? <span className="muted small">waiting</span>
          : <span className="small">{fmt.date(p.confirmed_on)}{p.confirmed_by && ` · ${p.confirmed_by}`}{p.comment && <div className="muted">{p.comment}</div>}</span> },
        { h: '', r: (p) => canEdit && p.latest && <div className="row" style={{ justifyContent: 'flex-end' }}>
          {p.status === 'Sent' && <button className="sm primary" onClick={() => setForm({ kind: 'reply', month: p.month, pack: p })}>Record reply</button>}
          <button className="sm" onClick={() => setForm({ kind: 'reissue', month: p.month, pack: p })}>Re-issue</button></div> }]} />
      {form && form.kind !== 'reply' && <FormModal title={`${form.kind === 'send' ? 'Pack sent to client' : `Re-issue pack as v${form.pack.version + 1}`} · ${fmt.month(form.month)}`}
        initial={{ sent_on: today, sent_to: form.pack?.sent_to || '' }} onClose={() => setForm(null)}
        fields={[{ k: 'sent_on', label: 'Sent on', type: 'date', required: true },
          { k: 'sent_to', label: 'Sent to (client recipient)', required: true, full: true, help: 'You are recorded as the sender' }]}
        onSubmit={async (v) => {
          await act(() => api.post(`/sows/${s.id}/timesheet-pack/send`, { month: form.month, reissue: form.kind === 'reissue', ...v }), form.kind === 'send' ? 'Pack marked sent' : 'Pack re-issued')
          setForm(null); reload()
        }} />}
      {form?.kind === 'reply' && <FormModal title={`Client reply · ${fmt.month(form.month)} v${form.pack.version}`}
        initial={{ status: 'Confirmed', replied_on: today }} onClose={() => setForm(null)}
        fields={[{ k: 'status', label: 'Reply', type: 'select', options: ['Confirmed', 'Changes requested'].map((x) => ({ v: x, l: x })), required: true },
          { k: 'replied_on', label: 'Date of the reply', type: 'date', required: true },
          { k: 'confirmed_by', label: 'Confirmed by (client person)', help: 'Needed when confirmed' },
          { k: 'comment', label: 'Changes asked for', type: 'textarea', full: true, help: 'Needed when changes are requested. Then re-issue the pack.' }]}
        onSubmit={async (v) => {
          await act(() => api.post(`/timesheet-pack-confirmations/${form.pack.id}/reply`, v), 'Reply recorded')
          setForm(null); reload()
        }} />}
    </div>
  )
}

export function SowTrackerButton({ accounts }) {
  const [open, setOpen] = useState(false)
  const [acc, setAcc] = useState('')
  return (
    <>
      <button onClick={() => setOpen(true)}>Download SOW tracker</button>
      {open && <Modal title="SOW tracker (.xlsx)" onClose={() => setOpen(false)}>
        <p className="small">Same columns as the client SOW tracker: SOW, FY, Sandhata ref, FF / RICOH / bid ID, manager, SPOCs, values, dates, FF dates, POs, status and status updates.</p>
        <label className="f">Account
          <select value={acc} onChange={(e) => setAcc(e.target.value)}>
            <option value="">All accounts</option>
            {(accounts || []).map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
          </select>
        </label>
        <div className="modal-actions">
          <button onClick={() => setOpen(false)}>Cancel</button>
          <button className="primary" onClick={() => { api.download(`/exports/sow-tracker.xlsx${acc ? `?account_id=${acc}` : ''}`, 'SOW_Tracker.xlsx'); setOpen(false) }}>Download</button>
        </div>
      </Modal>}
    </>
  )
}

export function SowTrackerImportButton({ accounts }) {
  const { user } = useApp()
  const [open, setOpen] = useState(false)
  const [acc, setAcc] = useState('')
  const [project, setProject] = useState('')
  const [file, setFile] = useState(null)
  const [res, setRes] = useState(null)
  const [projects] = useLoad('/projects')
  const act = useAction()
  if (!user || !['pmo', 'finance', 'admin'].includes(user.role)) return null
  const mine = (projects || []).filter((p) => String(p.account_id) === acc && p.status !== 'Closed')
  const close = () => { setOpen(false); setRes(null); setFile(null) }
  const run = async () => {
    const q = new URLSearchParams({ account_id: acc, ...(project ? { project_id: project } : {}) })
    setRes(await act(() => api.upload(`/imports/sow-tracker?${q}`, file), 'Import finished'))
  }
  return (
    <>
      <button onClick={() => setOpen(true)}>Import SOW tracker</button>
      {open && <Modal title="Import SOW tracker (.xlsx)" onClose={close}>
        <p className="small">Rows match SOWs by Sandhata Ref; other rows create new SOWs. Vodafone PO and RICOH PO numbers become received POs.
          Empty and N/A cells change nothing. Signed SOWs keep their description, value and dates. Uploading again updates in place.</p>
        <div className="form">
          <label className="f">Account
            <select value={acc} onChange={(e) => { setAcc(e.target.value); setProject('') }}>
              <option value="">Choose…</option>
              {(accounts || []).map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
            </select>
          </label>
          <label className="f">Project for new SOWs
            <select value={project} onChange={(e) => setProject(e.target.value)} disabled={!acc}>
              <option value="">Latest open project</option>
              {mine.map((p) => <option key={p.id} value={p.id}>{p.code} · {p.name}</option>)}
            </select>
          </label>
          <label className="f full">Tracker file<input type="file" accept=".xlsx,.xlsm" onChange={(e) => setFile(e.target.files[0])} /></label>
        </div>
        {res && <div className={res.skipped.length > 0 ? 'alert' : 'alert ok'} style={{ marginTop: 14 }}>
          {res.rows} rows read · {res.created} created · {res.updated} updated · {res.unchanged} unchanged · {res.skipped.length} skipped
          {res.skipped.length > 0 && <div>Skipped: {res.skipped.map((x) => `row ${x.row}${x.ref ? ` (${x.ref})` : ''}: ${x.reason}`).join('; ')}</div>}
          {res.notes.length > 0 && <div>Notes: {res.notes.map((x) => `row ${x.row} (${x.ref}): ${x.note}`).join('; ')}</div>}
        </div>}
        <div className="modal-actions">
          <button onClick={close}>Done</button>
          <button className="primary" disabled={!acc || !file} onClick={run}>Import</button>
        </div>
      </Modal>}
    </>
  )
}

export function InvoiceRegisterButton() {
  const [open, setOpen] = useState(false)
  const [v, setV] = useState({ date_from: '', date_to: '', entity: '', drafts: false })
  const q = () => new URLSearchParams(Object.entries(v).filter(([, x]) => x)).toString()
  return (
    <>
      <button onClick={() => setOpen(true)}>Invoice register</button>
      {open && <Modal title="Invoice register (.xlsx)" onClose={() => setOpen(false)}>
        <p className="small">BU ID, invoice number, company, dates, service period, rate, days, net, VAT, gross, paid, comments and PO number, by invoice date.</p>
        <div className="form">
          <label className="f">Invoice date from<input type="date" value={v.date_from} onChange={(e) => setV({ ...v, date_from: e.target.value })} /></label>
          <label className="f">to<input type="date" value={v.date_to} onChange={(e) => setV({ ...v, date_to: e.target.value })} /></label>
          <label className="f">Billing entity<select value={v.entity} onChange={(e) => setV({ ...v, entity: e.target.value })}>
            <option value="">All</option>{['UK', 'US', 'IN', 'AE'].map((x) => <option key={x}>{x}</option>)}</select></label>
          <label className="f">Include drafts<input type="checkbox" style={{ width: 'auto' }} checked={v.drafts} onChange={(e) => setV({ ...v, drafts: e.target.checked })} /></label>
        </div>
        <div className="modal-actions">
          <button onClick={() => setOpen(false)}>Cancel</button>
          <button className="primary" onClick={() => { api.download(`/exports/invoice-register.xlsx?${q()}`, 'Invoice_tracker.xlsx'); setOpen(false) }}>Download</button>
        </div>
      </Modal>}
    </>
  )
}

// E12-S05: past invoices from the finance Invoice_tracker workbook, kept as history (never posted to Books / Xero)
export function InvoiceTrackerImport({ onDone }) {
  const [rep, setRep] = useState(null)
  const act = useAction()
  const pick = async (e) => {
    const f = e.target.files[0]; e.target.value = ''; if (!f) return
    const r = await act(() => api.upload('/invoices/import-tracker', f)); if (!r) return
    setRep(r); onDone && onDone()
  }
  return (
    <>
      <label className="btn">Import invoice tracker<input type="file" accept=".xlsx,.xlsm" hidden onChange={pick} /></label>
      {rep && <Modal title="Invoice tracker imported" wide onClose={() => setRep(null)}>
        <p className="small">{rep.rows} rows read · {rep.created} created · {rep.updated} updated · {rep.skipped.length} skipped.
          Imported invoices are history: they are not posted to Zoho Books or Xero.</p>
        <Table rows={Object.entries(rep.totals).map(([cur, t]) => ({ cur, ...t }))} empty="Nothing imported" cols={[
          { h: 'Currency', k: 'cur' }, { h: 'Net', r: (t) => fmt.money(t.net, t.cur) }, { h: 'VAT', r: (t) => fmt.money(t.vat, t.cur) },
          { h: 'Gross', r: (t) => fmt.money(t.gross, t.cur) }, { h: 'Paid', r: (t) => fmt.money(t.paid, t.cur) }]} />
        {(rep.imported || []).length > 0 && <>
          <h3 style={{ marginTop: 14 }}>Imported</h3>
          <Table rows={rep.imported} cols={[{ h: 'Row', k: 'row' }, { h: 'Invoice', k: 'number' }, { h: 'Result', k: 'action' }, { h: 'Filed under SOW', k: 'sow_number' }]} />
        </>}
        {rep.skipped.length > 0 && <>
          <h3 style={{ marginTop: 14 }}>Skipped rows</h3>
          <Table rows={rep.skipped} cols={[{ h: 'Row', k: 'row' }, { h: 'Reason', k: 'reason' }]} />
        </>}
        <div className="modal-actions"><button className="primary" onClick={() => setRep(null)}>Close</button></div>
      </Modal>}
    </>
  )
}

export function BillToCompanies({ accountId, canEdit }) {
  const [rows, reload] = useLoad('/bill-to-companies')
  const [edit, setEdit] = useState(null)
  const act = useAction()
  const mine = (rows || []).filter((r) => r.account_id === accountId)
  return (
    <div className="card flush" style={{ marginTop: 16 }}>
      <div className="row" style={{ justifyContent: 'space-between', padding: '14px 16px 0' }}>
        <div><h2 style={{ margin: 0 }}>Bill-to companies</h2>
          <p className="muted small" style={{ margin: '4px 0 0' }}>The client legal entities we invoice. VAT and invoice numbering follow the company, e.g. no UK VAT for Vodafone Procurement Company.</p></div>
        {canEdit && <button className="sm" onClick={() => setEdit({ account_id: accountId, tax_treatment: 'standard', active: true })}>+ Company</button>}
      </div>
      <Table rows={mine} empty="No bill-to companies: invoices go to the account name with the entity’s VAT." onRow={canEdit ? setEdit : undefined} cols={[
        { h: 'Company', r: (b) => <b>{b.name}</b> }, { h: 'VAT', r: (b) => TAX[b.tax_treatment] || b.tax_treatment },
        { h: 'Invoice prefix', r: (b) => b.invoice_prefix || <span className="muted">account’s</span> }, { h: 'VAT number', k: 'vat_number' },
        { h: 'Active', r: (b) => (b.active === false ? 'No' : 'Yes') }]} />
      {edit && <FormModal title={edit.id ? 'Edit bill-to company' : 'New bill-to company'} wide initial={edit} onClose={() => setEdit(null)}
        fields={[{ k: 'name', label: 'Legal name', required: true, full: true },
          { k: 'tax_treatment', label: 'VAT treatment', type: 'select', options: Object.entries(TAX).map(([v, l]) => ({ v, l })) },
          { k: 'vat_number', label: 'VAT number' },
          { k: 'invoice_prefix', label: 'Invoice prefix', placeholder: 'e.g. VPC', help: 'Empty = the account’s prefix' },
          { k: 'invoice_number_format', label: 'Number format', placeholder: '{prefix}{yyyy}{mm}{dd}{seq:2}', help: 'Empty = the account’s format' },
          { k: 'accounting_tax_code', label: 'Books tax id / Xero tax type', help: 'For zero-rated or reverse-charge invoices' },
          { k: 'address', label: 'Address', type: 'textarea', full: true }, { k: 'active', label: 'Active', type: 'checkbox' }]}
        onSubmit={async (v) => {
          const body = { ...v, account_id: accountId }
          await act(() => (v.id ? api.put(`/bill-to-companies/${v.id}`, body) : api.post('/bill-to-companies', body)), 'Saved')
          setEdit(null); reload()
        }} />}
    </div>
  )
}
