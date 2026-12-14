import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, fmt } from '../api'
import { Badge, Kpi, Modal, Table, Tabs, useAction, useLoad } from '../components/ui'

export default function PurchaseOrders() {
  const [rows, reload] = useLoad('/purchase-orders')
  const [tab, setTab] = useState('Awaiting PO')
  const [open, setOpen] = useState(null)
  const waiting = (rows || []).filter((p) => ['Requested', 'Awaiting Client Approval'].includes(p.status))
  const list = tab === 'Awaiting PO' ? waiting : tab === 'Received' ? (rows || []).filter((p) => p.status === 'Received') : rows
  return (
    <>
      <div className="page-head"><div><h1>Purchase orders</h1>
        <p>A PO request is raised automatically when a SOW is signed. Log every chase and the next follow-up date until the client releases the PO (e.g. in SAP Ariba).</p></div></div>
      <div className="grid g4" style={{ marginBottom: 16 }}>
        <Kpi label="Awaiting client PO" value={waiting.length} />
        <Kpi label="Follow-ups overdue" value={waiting.filter((p) => p.overdue_follow_up).length} warn={waiting.some((p) => p.overdue_follow_up)} />
        <Kpi label="Longest wait" value={`${Math.max(0, ...waiting.map((p) => p.days_waiting || 0))} days`} />
        <Kpi label="Value awaiting PO" value={fmt.money(waiting.reduce((a, p) => a + (p.currency === 'GBP' ? p.amount : 0), 0))} sub="GBP-denominated" />
      </div>
      <Tabs tabs={['Awaiting PO', 'Received', 'All']} on={tab} set={setTab} />
      <div className="card flush">
        <Table rows={list} onRow={(p) => setOpen(p.id)} cols={[
          { h: 'SOW', r: (p) => <b>{p.sow_number}</b> }, { h: 'Account', k: 'account' }, { h: 'PO number', r: (p) => p.po_number || '—' },
          { h: 'Status', r: (p) => <Badge s={p.status} /> }, { h: 'Amount', n: 1, r: (p) => fmt.money(p.amount, p.currency) },
          { h: 'Remaining', n: 1, r: (p) => p.status === 'Received' && p.remaining !== undefined ? fmt.money(p.remaining, p.currency) : '—' },
          { h: 'Requested', r: (p) => fmt.date(p.requested_on) }, { h: 'Waiting', n: 1, r: (p) => p.days_waiting != null ? `${p.days_waiting} d` : '—' },
          { h: 'Next follow-up', r: (p) => p.next_follow_up ? <span className={p.overdue_follow_up ? 'badge red' : ''}>{fmt.date(p.next_follow_up)}</span> : '—' },
        ]} />
      </div>
      {open && <PoDrawer id={open} onClose={() => { setOpen(null); reload() }} />}
    </>
  )
}

function PoDrawer({ id, onClose }) {
  const [p, reload] = useLoad(`/purchase-orders/${id}`)
  const [chase, setChase] = useState({ channel: 'Email', next_follow_up: new Date(Date.now() + 7 * 864e5).toISOString().slice(0, 10) })
  const [rec, setRec] = useState({})
  const act = useAction()
  if (!p) return null
  const waiting = ['Requested', 'Awaiting Client Approval'].includes(p.status)
  return (
    <Modal title={`PO for ${p.sow_number}`} onClose={onClose} wide>
      <div className="meta" style={{ marginBottom: 16 }}>
        <div><span>Account</span><b>{p.account}</b></div><div><span>SOW</span><b><Link to={`/sows/${p.sow_id}`}>{p.sow_number}</Link></b></div>
        <div><span>Status</span><b><Badge s={p.status} /></b></div><div><span>Amount</span><b>{fmt.money(p.amount, p.currency)}</b></div>
        <div><span>PO number</span><b>{p.po_number || '—'}</b></div>{p.consumed !== undefined && <div><span>Invoiced against PO</span><b>{fmt.money(p.consumed, p.currency)}</b></div>}
        <div><span>Valid to</span><b>{fmt.date(p.valid_to)}</b></div>{p.remaining !== undefined && <div><span>Remaining</span><b>{fmt.money(p.remaining, p.currency)}</b></div>}
      </div>
      {waiting && (
        <div className="grid g2" style={{ marginBottom: 16 }}>
          <div className="card">
            <h2>Log a chase</h2>
            <div className="form">
              <label className="f">Channel<select value={chase.channel} onChange={(e) => setChase({ ...chase, channel: e.target.value })}>{['Email', 'Call', 'Meeting', 'Procurement portal'].map((c) => <option key={c}>{c}</option>)}</select></label>
              <label className="f">Contact<input value={chase.contact || ''} onChange={(e) => setChase({ ...chase, contact: e.target.value })} /></label>
              <label className="f full">Notes<input value={chase.notes || ''} onChange={(e) => setChase({ ...chase, notes: e.target.value })} /></label>
              <label className="f">Next follow-up<input type="date" value={chase.next_follow_up} onChange={(e) => setChase({ ...chase, next_follow_up: e.target.value })} /></label>
            </div>
            <button className="primary" style={{ marginTop: 12 }} onClick={async () => { await act(() => api.post(`/purchase-orders/${id}/chase`, chase), 'Chase logged'); setChase({ ...chase, notes: '' }); reload() }}>Log chase</button>
          </div>
          <div className="card">
            <h2>PO received</h2>
            <div className="form">
              <label className="f full">Client PO number *<input placeholder="e.g. Ariba PO 45009…" value={rec.po_number || ''} onChange={(e) => setRec({ ...rec, po_number: e.target.value })} /></label>
              <label className="f">PO amount ({p.currency})<input type="number" placeholder={p.amount} value={rec.amount ?? ''} onChange={(e) => setRec({ ...rec, amount: Number(e.target.value) })} /></label>
              <label className="f">Valid to<input type="date" value={rec.valid_to || ''} onChange={(e) => setRec({ ...rec, valid_to: e.target.value })} /></label>
              <label className="f">Issued by<input placeholder="Client, or e.g. RICOH" value={rec.issued_by || ''} onChange={(e) => setRec({ ...rec, issued_by: e.target.value })} /></label>
            </div>
            <button className="primary" style={{ marginTop: 12 }} disabled={!rec.po_number} onClick={async () => { await act(() => api.post(`/purchase-orders/${id}/receive`, rec), 'PO received. Project is now Active and can be invoiced.'); onClose() }}>Mark received</button>
          </div>
        </div>
      )}
      {p.status === 'Received' && (
        <div className="card" style={{ marginBottom: 16 }}>
          <h2>Change PO value or validity</h2>
          <p className="small muted" style={{ marginTop: 0 }}>Changes to a received PO need Finance approval before they apply.</p>
          <div className="form">
            <label className="f">New amount ({p.currency})<input type="number" placeholder={p.amount} value={rec.amount ?? ''} onChange={(e) => setRec({ ...rec, amount: Number(e.target.value) })} /></label>
            <label className="f">Valid to<input type="date" value={rec.valid_to || ''} onChange={(e) => setRec({ ...rec, valid_to: e.target.value })} /></label>
            <label className="f full">Reason<input value={rec.reason || ''} placeholder="e.g. client issued a PO amendment for added scope" onChange={(e) => setRec({ ...rec, reason: e.target.value })} /></label>
          </div>
          <button className="primary" style={{ marginTop: 12 }} disabled={!rec.amount && !rec.valid_to}
            onClick={async () => { const r = await act(() => api.put(`/purchase-orders/${id}`, rec)); act(async () => r, r.message || 'Saved'); setRec({}); reload() }}>Request change</button>
        </div>
      )}
      <h2>Chase history</h2>
      <Table rows={p.chases} empty="No chases logged yet" cols={[{ h: 'When', r: (c) => fmt.date(c.created_at) }, { h: 'Channel', k: 'channel' }, { h: 'Contact', k: 'contact' },
        { h: 'Notes', k: 'notes' }, { h: 'Next follow-up', r: (c) => fmt.date(c.next_follow_up) }, { h: 'By', k: 'user' }]} />
    </Modal>
  )
}
