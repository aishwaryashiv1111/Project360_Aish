import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, fmt } from '../api'
import { Badge, FormModal, Table, opts, useAction, useLoad } from '../components/ui'

export default function Intakes() {
  const [rows, reload] = useLoad('/pmo/intakes')
  const [users] = useLoad('/users')
  const [accept, setAccept] = useState(null)
  const act = useAction()
  const pending = (rows || []).filter((r) => r.status === 'New')
  return (
    <>
      <div className="page-head">
        <div><h1>PMO inbox</h1><p>Every Closed-Won deal lands here automatically. Accept it, assign a project manager and start the SOW.</p></div>
      </div>
      {pending.length > 0 && <div className="alert">{pending.length} hand-off(s) waiting for PMO.</div>}
      <div className="card flush">
        <Table rows={rows} cols={[
          { h: 'Received', r: (i) => fmt.date(i.created_at) },
          { h: 'Deal', r: (i) => <Link to={`/deals/${i.deal_id}`}>{i.deal_name}</Link> },
          { h: 'Account', k: 'account' }, { h: 'Type', k: 'deal_type' },
          { h: 'Value', n: 1, r: (i) => fmt.money(i.amount, i.currency) },
          { h: 'Account Head', k: 'account_head' }, { h: 'Client requester', k: 'client_requester' },
          { h: 'Project', r: (i) => i.project_id ? <Link to={`/projects/${i.project_id}`}>{i.project_code}</Link> : '—' },
          { h: 'PM', k: 'pm' }, { h: 'Status', r: (i) => <Badge s={i.status} /> },
          { h: '', r: (i) => i.status === 'New' && (
            <div className="row">
              <button className="sm primary" onClick={() => setAccept(i)}>Accept</button>
              <button className="sm danger" onClick={async () => { const reason = prompt('Reason for rejecting?'); if (reason) { await act(() => api.post(`/pmo/intakes/${i.id}/reject`, { reason }), 'Rejected'); reload() } }}>Reject</button>
            </div>) },
        ]} />
      </div>
      {accept && <FormModal title={`Accept: ${accept.deal_name}`} submitLabel="Accept and assign" onClose={() => setAccept(null)}
        fields={[{ k: 'pm_id', label: 'Project manager / SOW Lead', type: 'select', num: true, options: opts(users?.filter((u) => u.role === 'pmo'), (u) => `${u.name} (${u.title})`) },
          { k: 'notes', label: 'Notes for the team', type: 'textarea', full: true }]}
        onSubmit={async (v) => { await act(() => api.post(`/pmo/intakes/${accept.id}/accept`, v), 'Accepted. Next: create the SOW from the project page'); setAccept(null); reload() }} />}
    </>
  )
}
