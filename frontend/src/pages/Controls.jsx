import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, fmt } from '../api'
import { Badge, Kpi, Table, Tabs, useAction, useApp, useLoad } from '../components/ui'

const SEV = { high: 'red', medium: 'amber', low: '' }
const TYPE_LABEL = {
  crm_sync: 'CRM hand-off', intake_waiting: 'PMO inbox', missing_timesheets: 'Missing timesheets', unapproved_time: 'Unapproved time',
  unmapped_job_code: 'Unmapped job code', sow_expired: 'SOW expired', sow_expiring: 'SOW expiring', sow_burn: 'SOW burn', po_missing: 'No PO',
  po_follow_up: 'PO follow-up', po_low: 'PO running low', po_expiry: 'PO expiry', rate_mismatch: 'Below rate card', project_inactive: 'Inactive project',
  onboarding: 'Onboarding', invoice_overdue: 'Overdue invoice', accounting_void: 'Void in accounting', invoice_anomaly: 'Invoice vs forecast',
  approval_waiting: 'Approval waiting',
}

export function Exceptions() {
  const [d, reload] = useLoad('/exceptions')
  const [area, setArea] = useState('All')
  const { user, toast } = useApp()
  const act = useAction()
  if (!d) return <div className="empty">Loading…</div>
  const areas = ['All', ...Object.keys(d.summary.by_area)]
  const rows = d.items.filter((x) => area === 'All' || x.area === area)
  return (
    <>
      <div className="page-head">
        <div><h1>Exceptions</h1><p>People handle exceptions; the system handles the flow. Each item links to where it's fixed. A digest goes to each team every morning.</p></div>
        <div className="row">
          <button onClick={reload}>Refresh</button>
          {['pmo', 'finance', 'admin'].includes(user.role) && <button className="primary" onClick={async () => {
            const r = await act(() => api.post('/exceptions/digest'))
            toast(r.emailed.length ? `Digest emailed to ${r.emailed.map((x) => x.area).join(', ')}` : `Digest recorded (${r.total} items); email not configured`)
          }}>Send digest now</button>}
        </div>
      </div>
      <div className="grid g4" style={{ marginBottom: 16 }}>
        <Kpi label="Open exceptions" value={d.summary.total} />
        <Kpi label="High severity" value={d.summary.high} warn={d.summary.high > 0} />
        {Object.entries(d.summary.by_area).slice(0, 2).map(([a, v]) => <Kpi key={a} label={a} value={v.high + v.medium + v.low} sub={`${v.high} high · ${v.medium} medium · ${v.low} low`} />)}
      </div>
      <Tabs tabs={areas} on={area} set={setArea} />
      <div className="card flush">
        <Table rows={rows} empty="No exceptions. Everything is flowing." cols={[
          { h: 'Severity', r: (x) => <Badge s={x.severity} tone={SEV[x.severity]} /> },
          { h: 'Area', k: 'area' },
          { h: 'Type', r: (x) => TYPE_LABEL[x.type] || x.type },
          { h: 'What needs attention', r: (x) => <><b>{x.title}</b><div className="small muted">{x.detail}</div></> },
          { h: '', r: (x) => <Link to={x.link}><button className="sm">Open</button></Link> },
        ]} />
      </div>
    </>
  )
}

const KIND = { rate_exception: 'Below rate card', po_change: 'PO change', write_off: 'Invoice write-off' }

export function Approvals() {
  const [status, setStatus] = useState('Pending')
  const [rows, reload] = useLoad(`/approvals?status=${status}`)
  const [comment, setComment] = useState({})
  const act = useAction()
  const decide = async (a, approve) => {
    await act(() => api.post(`/approvals/${a.id}/decide`, { approve, comment: comment[a.id] || null }), approve ? 'Approved' : 'Rejected')
    reload()
  }
  return (
    <>
      <div className="page-head"><div><h1>Approvals</h1>
        <p>Maker-checker for prices below the rate card, changes to a received PO's value or validity, and invoice write-offs. You can't approve your own request.</p></div></div>
      <Tabs tabs={['Pending', 'Approved', 'Rejected', 'all']} on={status} set={setStatus} />
      <div className="card flush">
        <Table rows={rows} empty={status === 'Pending' ? 'Nothing waiting for approval.' : 'None.'} cols={[
          { h: 'Requested', r: (a) => fmt.date(a.created_at) },
          { h: 'Type', r: (a) => <Badge s={KIND[a.kind] || a.kind} tone="blue" /> },
          { h: 'Request', r: (a) => <><b>{a.title}</b>{a.reason && <div className="small muted">Reason: {a.reason}</div>}</> },
          { h: 'By', k: 'requested_by_name' },
          { h: 'Status', r: (a) => <><Badge s={a.status} />{a.decided_by_name && <div className="small muted">{a.decided_by_name}{a.comment ? `: ${a.comment}` : ''}</div>}</> },
          { h: '', r: (a) => a.status === 'Pending' && (a.can_decide ? (
            <div style={{ display: 'grid', gap: 6, minWidth: 220 }}>
              <input placeholder="Comment (optional)" value={comment[a.id] || ''} onChange={(e) => setComment({ ...comment, [a.id]: e.target.value })} />
              <div className="row"><button className="sm primary" onClick={() => decide(a, true)}>Approve</button><button className="sm danger" onClick={() => decide(a, false)}>Reject</button></div>
            </div>) : <span className="small muted">Waiting for Finance / Management</span>) },
        ]} />
      </div>
    </>
  )
}
