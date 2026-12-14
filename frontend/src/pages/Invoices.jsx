import { useState } from 'react'
import { api, fmt, lastMonth } from '../api'
import { Badge, Flow, FormModal, Kpi, Modal, Table, Tabs, useAction, useApp, useLoad } from '../components/ui'
import { InvoiceRegisterButton, InvoiceTrackerImport } from '../components/ClientOutputs'

const INV_FLOW = ['Draft', 'Milestone Submitted', 'GRN Approved', 'Submitted', 'Paid']
const ACC = { zoho_books: 'Zoho Books', xero: 'Xero' }
const PORTALS = ['Ariba', 'Oracle']

// The fields asked for when submitting: the procurement route decides whether a portal reference is needed (#31).
// On a Fieldglass SOW (or one with no route) the invoice portal starts as the account's (e.g. Ariba for Vodafone).
function submitFields(route) {
  if (PORTALS.includes(route)) return [{ k: 'portal_ref', label: `${route} invoice reference`, required: true, full: true, help: 'An invoice number is assigned now' }]
  if (route === 'Email') return [{ k: 'portal_ref', label: 'Reference (optional)', full: true, help: 'Sent to the client by email. An invoice number is assigned now' }]
  return [{ k: 'portal_name', label: 'Invoice uploaded to', type: 'select', placeholder: 'Not uploaded to a portal',
    options: [...PORTALS, 'Fieldglass', ...(route ? [] : ['Email'])].map((x) => ({ v: x, l: x })) },
    { k: 'portal_ref', label: 'Portal invoice reference', type: 'custom', render: ({ value, onChange, values }) => <>
      <input value={value ?? ''} required={PORTALS.includes(values.portal_name)} onChange={(e) => onChange(e.target.value)} />
      <span className="muted small" style={{ fontWeight: 400 }}>{PORTALS.includes(values.portal_name) ? `Required for ${values.portal_name}. ` : ''}An invoice number is assigned now</span></> }]
}

export default function Invoices() {
  const [tab, setTab] = useState('Ready to invoice')
  const [month, setMonth] = useState(lastMonth())
  const [bill, reloadBill] = useLoad(`/invoices/billable?month=${month}`)
  const [rows, reload] = useLoad('/invoices')
  const [open, setOpen] = useState(null)
  const [override, setOverride] = useState(null)
  const { user, toast } = useApp()
  const act = useAction()
  const refresh = () => { reload(); reloadBill() }
  // req = { path, body }: re-sent with override_reason if Finance chooses to bill before the PO arrives
  const create = async (req, okMsg) => {
    try { const inv = await act(() => api.post(req.path, req.body || {}), okMsg); refresh(); setOpen(inv.id) } catch (e) {
      if (/No received PO/.test(e.message) && ['finance', 'admin'].includes(user.role)) setOverride(req)
      if (/already billed in the invoice tracker/.test(e.message) && ['finance', 'admin'].includes(user.role)) setOverride({ ...req, history: e.message })
    }
  }
  const open$ = (rows || []).filter((i) => !['Paid', 'Cancelled'].includes(i.status))
  return (
    <>
      <div className="page-head"><div><h1>Invoicing</h1>
        <p>Milestone invoices when a milestone is completed; month-end T&amp;M invoices from the approved reconciliation. Each is checked against the PO, then posted to Zoho Books (India) or Xero (UK), which issue the legal invoice.</p></div>
        <div className="row">{['finance', 'management', 'admin'].includes(user.role) && <InvoiceRegisterButton />}
        {['finance', 'admin'].includes(user.role) && <InvoiceTrackerImport onDone={refresh} />}
        {['finance', 'admin'].includes(user.role) && <button onClick={async () => { const r = await act(() => api.post('/integrations/accounting/sync-payments')); toast(`Payments (${r.mode}): ${r.checked} checked, ${r.marked_paid} marked paid${r.errors ? `, ${r.errors} errors` : ''}`); refresh() }}>Sync payments from Books / Xero</button>}</div>
      </div>
      <div className="grid g4" style={{ marginBottom: 16 }}>
        <Kpi label="Drafts" value={(rows || []).filter((i) => i.status === 'Draft').length} />
        <Kpi label="With client (Fieldglass / GRN)" value={(rows || []).filter((i) => ['Milestone Submitted', 'GRN Approved'].includes(i.status)).length} />
        <Kpi label="Submitted, unpaid" value={(rows || []).filter((i) => i.status === 'Submitted').length} />
        <Kpi label="Overdue" value={(rows || []).filter((i) => i.overdue).length} warn={(rows || []).some((i) => i.overdue)} />
      </div>
      <Tabs tabs={['Ready to invoice', 'Open invoices', 'All invoices']} on={tab} set={setTab} />
      {tab === 'Ready to invoice' && (
        <>
          <div className="row" style={{ marginBottom: 12 }}><span className="muted">Month for T&amp;M billing</span>
            <input type="month" value={month} onChange={(e) => setMonth(e.target.value)} style={{ width: 170 }} /></div>
          <div className="grid g2">
            <div className="card flush"><h2>Completed milestones</h2>
              <Table rows={bill?.milestones} empty="No completed, un-invoiced milestones" cols={[{ h: 'SOW', k: 'sow_number' }, { h: 'Account', k: 'account' },
                { h: 'Milestone', k: 'name' }, { h: 'Amount', n: 1, r: (m) => fmt.money(m.amount, m.currency) },
                { h: '', r: (m) => <button className="sm primary" onClick={() => create({ path: `/invoices/milestone/${m.id}` }, 'Milestone invoice drafted')}>Create invoice</button> }]} /></div>
            <div className="card flush"><h2>Month-end T&amp;M ({fmt.month(month)})</h2>
              <Table rows={bill?.monthly} empty="No signed T&M SOWs" cols={[{ h: 'SOW', r: (s) => <>{s.sow_number}<div className="small muted">{s.account}</div></> },
                { h: 'Reconciliation', r: (s) => <Badge s={s.recon_status} tone={s.recon_status === 'Approved' ? 'green' : 'amber'} /> },
                { h: 'Invoiceable', n: 1, r: (s) => fmt.money(s.invoiceable_value, s.currency) },
                { h: '', r: (s) => s.invoice_id ? <button className="sm" onClick={() => setOpen(s.invoice_id)}>View invoice</button>
                  : <button className="sm primary" disabled={s.recon_status !== 'Approved'} title={s.recon_status !== 'Approved' ? 'Reconciliation must be approved first' : ''}
                    onClick={() => create({ path: '/invoices/monthly', body: { sow_id: s.sow_id, month } }, 'Monthly invoice drafted')}>Create invoice</button> }]} /></div>
          </div>
        </>
      )}
      {tab !== 'Ready to invoice' && (
        <div className="card flush">
          <Table rows={tab === 'Open invoices' ? open$ : rows} onRow={(i) => setOpen(i.id)} cols={[
            { h: 'Number', r: (i) => <b>{i.number || 'Draft'}</b> }, { h: 'Account', k: 'account' }, { h: 'SOW', k: 'sow_number' }, { h: 'Kind', k: 'kind' },
            { h: 'Period', r: (i) => fmt.month(i.period) }, { h: 'PO', k: 'po_number' },
            { h: 'Portal', r: (i) => i.portal_name ? <span className="small">{i.portal_name}<div className="muted">{i.portal_ref}</div></span> : <span className="muted small">{i.route || '—'}</span> }, { h: 'Total', n: 1, r: (i) => fmt.money(i.total, i.currency) },
            { h: 'Accounting', r: (i) => i.accounting_system ? <span className="small">{ACC[i.accounting_system]}<div className="muted">{i.accounting_status}</div></span> : <span className="muted small">not posted</span> },
            { h: 'Due', r: (i) => <span className={i.overdue ? 'badge red' : ''}>{fmt.date(i.due_date)}</span> }, { h: 'Status', r: (i) => <><Badge s={i.status} />{i.confirmation_block && <div className="muted small">waiting for client confirmation</div>}</> }]} />
        </div>
      )}
      {open && <InvoiceModal id={open} onClose={() => { setOpen(null); refresh() }} />}
      {override && <FormModal title={override.history ? 'Month already billed in the invoice tracker' : 'Invoice without a received PO'} submitLabel="Create with override" onClose={() => setOverride(null)}
        fields={[{ k: 'reason', label: 'Reason (recorded on the invoice and in the audit log)', type: 'textarea', required: true, full: true, help: override.history }]}
        onSubmit={async (v) => {
          const { history, ...req } = override; setOverride(null)
          await create({ ...req, body: { ...(req.body || {}), [history ? 'history_override_reason' : 'override_reason']: v.reason } }, 'Invoice drafted with Finance override')
        }} />}
    </>
  )
}

function InvoiceModal({ id, onClose }) {
  const [i, reload] = useLoad(`/invoices/${id}`)
  const [step, setStep] = useState(null)
  const act = useAction()
  if (!i) return null
  return (
    <Modal title={`${i.number || 'Draft invoice'} · ${i.account}`} onClose={onClose} wide>
      {i.status !== 'Cancelled' && <Flow steps={(i.steps || []).includes(i.status) ? i.steps : INV_FLOW} current={i.status} />}
      <div className="meta" style={{ marginBottom: 14 }}>
        <div><span>SOW</span><b>{i.sow_number}</b></div><div><span>PO</span><b>{i.po_number || (i.override_reason ? 'Override' : '—')}</b></div>
        <div><span>Kind / period</span><b>{i.kind} · {fmt.month(i.period)}</b></div><div><span>Entity</span><b>{i.entity_code}</b></div>
        <div><span>Procurement route</span><b>{i.route || 'Not set'}</b></div><div><span>Fieldglass ref</span><b>{i.fieldglass_ref || '—'}</b></div>
        <div><span>Portal</span><b>{i.portal_name || '—'}</b></div><div><span>Portal ref</span><b>{i.portal_ref || i.ariba_ref || '—'}</b></div>
        <div><span>Issued</span><b>{fmt.date(i.issue_date)}</b></div><div><span>Due</span><b>{fmt.date(i.due_date)}</b></div>
        <div><span>Bill to</span><b>{i.bill_to_name || i.account}</b></div><div><span>Service period</span><b>{fmt.date(i.period_from)} – {fmt.date(i.period_to)}</b></div>
        <div><span>Register comment</span><b>{i.client_reference || '—'}</b></div><div><span>VAT</span><b>{i.tax_name || '—'} {i.tax_rate ? `${i.tax_rate}%` : ''}</b></div>
      </div>
      {['Draft', 'Milestone Submitted', 'GRN Approved'].includes(i.status) && !i.accounting_id && <div className="row" style={{ marginBottom: 12 }}>
        <button className="sm" onClick={() => setStep('details')}>Invoice number and register details</button></div>}
      {i.confirmation_block && <div className="alert">{i.confirmation_block}</div>}
      {i.override_reason && <div className="alert">{i.status === 'Cancelled' ? i.override_reason : <>Finance override: {i.override_reason}</>}</div>}
      <div className="card" style={{ marginBottom: 12, padding: 12 }}>
        <div className="row" style={{ justifyContent: 'space-between' }}>
          {i.accounting_id ? <span>Posted to <b>{ACC[i.accounting_system]}</b> as <b>{i.accounting_number}</b> · status {i.accounting_status || '—'}
            {i.balance_due != null && <> · balance {fmt.money(i.balance_due, i.currency)}</>}</span>
            : <span className="muted">Not yet in the accounting system. It is posted automatically when you submit it, or post it now to get the invoice number.</span>}
          {!i.accounting_id && !i.confirmation_block && ['Draft', 'Milestone Submitted', 'GRN Approved'].includes(i.status) &&
            <button className="sm primary" onClick={async () => { await act(() => api.post(`/invoices/${id}/post-accounting`), 'Posted to accounting'); reload() }}>Post to Books / Xero</button>}
        </div>
      </div>
      <Table rows={i.lines} cols={[{ h: 'Description', k: 'description' }, { h: 'Qty', n: 1, r: (l) => `${fmt.num(l.quantity, 2)} ${l.unit || ''}` },
        { h: 'Rate', n: 1, r: (l) => fmt.num(l.rate, 2) }, { h: 'Amount', n: 1, r: (l) => fmt.money(l.amount, i.currency) }]}
        foot={<>
          <tr className="total"><td colSpan={3} className="n">Subtotal</td><td className="n">{fmt.money(i.subtotal, i.currency)}</td></tr>
          <tr><td colSpan={3} className="n">{i.tax_name} @ {i.tax_rate}%</td><td className="n">{fmt.money(i.tax, i.currency)}</td></tr>
          <tr className="total"><td colSpan={3} className="n">Total</td><td className="n">{fmt.money(i.total, i.currency)}</td></tr></>} />
      <div className="modal-actions" style={{ justifyContent: 'space-between' }}>
        <button onClick={() => api.openDoc(`/invoices/${id}/document`)}>Print / PDF</button>
        <div className="row">
          {i.status === 'Submitted' && <button className="danger" onClick={() => setStep('write-off')}>Request write-off</button>}
          {i.allowed_transitions.map((to) => <button key={to} className={to === 'Cancelled' ? 'danger' : 'primary'} onClick={() => setStep(to)}>
          {{ 'Milestone Submitted': 'Submitted in Fieldglass', 'GRN Approved': 'GRN approved', Submitted: PORTALS.includes(i.route) ? `Submit in ${i.route}` : i.route === 'Email' ? 'Submit (email)' : 'Submit invoice', Paid: 'Mark paid', Cancelled: 'Cancel', Draft: 'Back to draft' }[to] || to}</button>)}</div>
      </div>
      {step === 'write-off' && <FormModal title="Request write-off" submitLabel="Send for approval" onClose={() => setStep(null)}
        fields={[{ k: 'reason', label: 'Why should this invoice be written off?', type: 'textarea', required: true, full: true,
          help: 'Finance or Management approves it (not you). Void the invoice in Zoho Books / Xero once approved.' }]}
        onSubmit={async (v) => { await act(() => api.post(`/invoices/${id}/write-off`, v), 'Write-off sent for approval'); setStep(null) }} />}
      {step === 'details' && <DetailsForm i={i} onClose={() => { setStep(null); reload() }} />}
      {step && step !== 'write-off' && step !== 'details' && <FormModal title={step} submitLabel="Confirm" onClose={() => setStep(null)}
        initial={step === 'Submitted' && !i.route?.match(/^(Ariba|Oracle|Email)$/) && i.default_portal ? { portal_name: i.default_portal } : {}}
        fields={step === 'Milestone Submitted' ? [{ k: 'fieldglass_ref', label: 'Fieldglass milestone / GRN request reference', required: true, full: true }]
          : step === 'Submitted' ? submitFields(i.route)
          : step === 'Paid' ? [{ k: 'paid_date', label: 'Payment date', type: 'date' }] : [{ k: 'note', label: 'Confirm', full: true, placeholder: 'Optional note' }]}
        onSubmit={async (v) => { await act(() => api.post(`/invoices/${id}/transition`, { to: step, ...v }), `Invoice: ${step}`); setStep(null); reload() }} />}
    </Modal>
  )
}

function DetailsForm({ i, onClose }) {
  const [next] = useLoad(`/invoices/${i.id}/next-number`)
  const act = useAction()
  if (!next) return null
  return (
    <FormModal title="Invoice number and register details" onClose={onClose}
      initial={{ number: i.number || '', client_reference: i.client_reference || '', period_from: i.period_from, period_to: i.period_to }}
      fields={[{ k: 'number', label: 'Invoice number', placeholder: next.number || 'Assigned by Books / Xero',
        help: next.number ? `Leave empty to use ${next.number} (client numbering) when submitted` : 'Leave empty to let Books / Xero number it' },
        { k: 'client_reference', label: 'Comments (register)', help: 'PO, SOW reference or person-month the client expects' },
        { k: 'period_from', label: 'Inv from', type: 'date' }, { k: 'period_to', label: 'Inv to', type: 'date' }]}
      onSubmit={async (v) => { await act(() => api.put(`/invoices/${i.id}/details`, v), 'Saved'); onClose() }} />
  )
}
