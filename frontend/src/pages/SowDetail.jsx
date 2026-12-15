import { useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { Bar, ComposedChart, CartesianGrid, Legend, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api, fmt } from '../api'
import { Badge, Flow, FormModal, Modal, Table, Tabs, opts, useAction, useApp, useLoad } from '../components/ui'
import { SowTrackerCard } from '../components/ClientOutputs'

const SOW_FLOW = ['Draft', 'In Review', 'Approved', 'Sent to Client', 'Signed']

function monthsBetween(start, end, extra = []) {
  const out = new Set(extra)
  if (start && end) {
    const d = new Date(start.slice(0, 7) + '-01'); const e = new Date(end.slice(0, 7) + '-01')
    let guard = 0
    while (d <= e && guard++ < 60) { out.add(d.toISOString().slice(0, 7)); d.setMonth(d.getMonth() + 1) }
  }
  return [...out].sort()
}

export default function SowDetail() {
  const { id } = useParams()
  const [s, reload] = useLoad(`/sows/${id}`)
  const [tab, setTab] = useState('Document')
  const [move, setMove] = useState(null)
  const act = useAction()
  if (!s) return <div className="empty">Loading…</div>
  const locked = s.status !== 'Draft'
  return (
    <>
      <div className="page-head">
        <div>
          <p><Link to={`/projects/${s.project_id}`}>{s.project_code} · {s.project_name}</Link> / {s.account}</p>
          <h1>{s.number} <span className="muted" style={{ fontWeight: 400 }}>v{s.version}</span></h1>
          <p>{s.title} · {s.sow_type}{s.parent_number && <> of <b>{s.parent_number}</b></>}</p>
        </div>
        <div className="row">
          <button onClick={() => api.openDoc(`/sows/${id}/document`)}>Print / PDF</button>
          {s.allowed_transitions.map((to) => <button key={to} className={to === 'Draft' ? '' : 'primary'} onClick={() => setMove(to)}>{to === 'Draft' ? 'Send back to Draft' : `→ ${to}`}</button>)}
        </div>
      </div>
      <Flow steps={SOW_FLOW} current={s.status} />
      <div className="card" style={{ marginBottom: 16 }}>
        <div className="meta">
          <div><span>Value</span><b>{fmt.money(s.value, s.currency)}</b></div><div><span>Billing model</span><b>{s.billing_model}</b></div>
          <div><span>Term</span><b>{fmt.date(s.start_date)} – {fmt.date(s.end_date)}</b></div><div><span>Billing entity</span><b>{s.entity_code}</b></div>
          <div><span>Forecast revenue</span><b>{fmt.money(s.forecast.revenue, s.currency)}</b></div>
          {s.forecast.margin_pct !== undefined && <div><span>Forecast margin</span><b>{fmt.pct(s.forecast.margin_pct)}</b></div>}
          <div><span>Fieldglass SOW ID</span><b>{s.fieldglass_sow_id || '—'}</b></div>
          <div><span>PO</span><b>{s.po_number || (s.po_status ? <Badge s={s.po_status} /> : '—')}</b></div>
        </div>
        {s.extensions.length > 0 && <p className="small">Extensions: {s.extensions.map((e) => <Link key={e.id} to={`/sows/${e.id}`} style={{ marginRight: 10 }}>{e.number} ({e.status})</Link>)}</p>}
        {locked && s.status !== 'Signed' && <div className="alert info" style={{ margin: '12px 0 0' }}>Content is locked while the SOW is {s.status}. Send it back to Draft to edit (creates a new version).</div>}
        {s.status === 'Signed' && <div className="alert ok" style={{ margin: '12px 0 0' }}>Signed SOWs are locked. Create an extension SOW from the project for changes.</div>}
      </div>
      <SowTrackerCard s={s} reload={reload} />
      <Tabs tabs={['Document', 'Resource forecast', 'Milestones', 'Purchase orders', ...(s.invoices ? ['Invoices'] : []), 'History']} on={tab} set={setTab} />
      {tab === 'Document' && <DocumentTab s={s} locked={locked} reload={reload} />}
      {tab === 'Resource forecast' && <ForecastTab s={s} reload={reload} />}
      {tab === 'Milestones' && <MilestonesTab s={s} reload={reload} />}
      {tab === 'Purchase orders' && <div className="card flush"><Table rows={s.purchase_orders} cols={[
        { h: 'PO number', r: (p) => p.po_number || '—' }, { h: 'Status', r: (p) => <Badge s={p.status} /> }, { h: 'Amount', n: 1, r: (p) => fmt.money(p.amount, p.currency) },
        ...(s.invoices ? [{ h: 'Invoiced', n: 1, r: (p) => fmt.money(p.consumed, p.currency) }, { h: 'Remaining', n: 1, r: (p) => fmt.money(p.remaining, p.currency) }] : []),
        { h: 'Next follow-up', r: (p) => fmt.date(p.next_follow_up) }, { h: '', r: () => <Link to="/purchase-orders">Manage</Link> }]} /></div>}
      {tab === 'Invoices' && s.invoices && <div className="card flush"><Table rows={s.invoices} cols={[{ h: 'Number', r: (i) => i.number || 'Draft' }, { h: 'Kind', k: 'kind' },
        { h: 'Period', k: 'period' }, { h: 'Subtotal', n: 1, r: (i) => fmt.money(i.subtotal, i.currency) }, { h: 'Total', n: 1, r: (i) => fmt.money(i.total, i.currency) },
        { h: 'Status', r: (i) => <Badge s={i.status} /> }]} /></div>}
      {tab === 'History' && <div className="card flush"><Table rows={[...s.history].reverse()} cols={[{ h: 'When', r: (h) => new Date(h.at).toLocaleString('en-GB') },
        { h: 'By', k: 'by' }, { h: 'Change', r: (h) => `${h.from || '—'} → ${h.to}` }, { h: 'Comment', k: 'comment' }]} /></div>}
      {move && <FormModal title={`Move SOW to ${move}`} submitLabel="Confirm" onClose={() => setMove(null)}
        initial={{ fieldglass_sow_id: s.fieldglass_sow_id }}
        fields={[...(move === 'Signed' ? [{ k: 'fieldglass_sow_id', label: 'Client reference (e.g. SAP Fieldglass SOW ID)', help: 'Required, or explain in the comment' }] : []),
          { k: 'comment', label: 'Comment', type: 'textarea', full: true }]}
        onSubmit={async (v) => { await act(() => api.post(`/sows/${id}/transition`, { to: move, ...v }), move === 'Signed' ? 'Signed. A PO request has been raised.' : `Moved to ${move}`); setMove(null); reload() }} />}
    </>
  )
}

function DocumentTab({ s, locked, reload }) {
  const [v, setV] = useState({ title: s.title, value: s.value, start_date: s.start_date, end_date: s.end_date, sections: s.sections })
  const act = useAction()
  const setSec = (i, k, x) => setV((o) => ({ ...o, sections: o.sections.map((sec, j) => (j === i ? { ...sec, [k]: x } : sec)) }))
  if (locked) return (
    <div className="card">{s.sections.map((sec, i) => <div key={i} style={{ marginBottom: 16 }}><h3>{sec.title}</h3><div style={{ whiteSpace: 'pre-wrap' }}>{sec.body}</div></div>)}</div>
  )
  return (
    <div className="card">
      <div className="form" style={{ marginBottom: 14 }}>
        <label className="f full">Title<input value={v.title} onChange={(e) => setV({ ...v, title: e.target.value })} /></label>
        <label className="f">Value ({s.currency})<input type="number" value={v.value} onChange={(e) => setV({ ...v, value: Number(e.target.value) })} /></label>
        <span />
        <label className="f">Start<input type="date" value={v.start_date || ''} onChange={(e) => setV({ ...v, start_date: e.target.value })} /></label>
        <label className="f">End<input type="date" value={v.end_date || ''} onChange={(e) => setV({ ...v, end_date: e.target.value })} /></label>
      </div>
      {v.sections.map((sec, i) => (
        <div className="section-edit" key={i}>
          <div className="row" style={{ marginBottom: 6 }}>
            <input value={sec.title} onChange={(e) => setSec(i, 'title', e.target.value)} style={{ fontWeight: 600, flex: 1 }} />
            <button className="sm danger" onClick={() => setV({ ...v, sections: v.sections.filter((_, j) => j !== i) })}>Remove</button>
          </div>
          <textarea value={sec.body} onChange={(e) => setSec(i, 'body', e.target.value)} />
        </div>
      ))}
      <div className="row">
        <button onClick={() => setV({ ...v, sections: [...v.sections, { title: 'New section', body: '' }] })}>Add section</button>
        <button className="primary" onClick={async () => { await act(() => api.put(`/sows/${s.id}`, v), 'SOW saved'); reload() }}>Save SOW</button>
      </div>
    </div>
  )
}

function ForecastTab({ s, reload }) {
  const [rates] = useLoad('/rate-cards')
  const [emps] = useLoad('/employees')
  const [add, setAdd] = useState(false)
  const [draft, setDraft] = useState({})
  const [rep, setRep] = useState(null)
  const [sheet, setSheet] = useState('')
  const { user } = useApp()
  const act = useAction()
  const locked = s.status === 'Signed'
  const canUpload = s.status === 'Draft' && ['admin', 'pmo'].includes(user.role)
  const upload = async (e) => {
    const file = e.target.files[0]; e.target.value = ''; if (!file) return
    const q = sheet.trim() ? `?sheet=${encodeURIComponent(sheet.trim())}` : ''
    const r = await act(() => api.upload(`/sows/${s.id}/forecast/upload${q}`, file)); if (!r) return
    setRep(r); reload()
  }
  const months = useMemo(() => monthsBetween(s.start_date, s.end_date, s.forecast_lines.flatMap((f) => Object.keys(f.mandays || {}))), [s])
  const val = (f, m) => (draft[f.id]?.[m] ?? f.mandays?.[m] ?? '')
  const saveCell = async (f, m, x) => {
    const mandays = { ...(f.mandays || {}), [m]: x === '' ? 0 : Number(x) }
    await act(() => api.put(`/forecast/${f.id}`, { mandays }))
    setDraft((d) => { const n = { ...d }; if (n[f.id]) delete n[f.id][m]; return n })
    reload()
  }
  const fill = async (f) => {
    const n = Number(prompt('Mandays per month for every month in the term?', '20'))
    if (!isNaN(n)) { await act(() => api.put(`/forecast/${f.id}`, { mandays: Object.fromEntries(months.map((m) => [m, n])) }), 'Filled'); reload() }
  }
  const F = s.forecast
  const costs = F.cost !== undefined // the server leaves cost and margin out for sales (story #3)
  const c = (v) => (costs ? fmt.num(v, 0) : '—')
  const chart = F.months.map((r) => (costs ? { month: fmt.month(r.month), Revenue: r.revenue, Cost: r.cost, 'Margin %': r.margin_pct } : { month: fmt.month(r.month), Revenue: r.revenue }))
  return (
    <>
      {s.forecast_lines.some((f) => ['Pending', 'Rejected'].includes(f.rate_status)) && <div className="alert">Some day rates are below the rate card. Finance must approve them (Approvals) before this SOW can be approved or sent.</div>}
      <div className="grid g4" style={{ marginBottom: 16 }}>
        <div className="card kpi"><div className="label">Total mandays</div><div className="value">{fmt.num(F.total_mandays)}</div></div>
        <div className="card kpi"><div className="label">Forecast revenue</div><div className="value">{fmt.money(F.revenue, s.currency)}</div>
          <div className="sub">{F.variance_to_sow >= 0 ? '+' : ''}{fmt.money(F.variance_to_sow, s.currency)} vs SOW value</div></div>
        {costs && <div className="card kpi"><div className="label">Forecast cost</div><div className="value">{fmt.money(F.cost, s.currency)}</div></div>}
        {costs && <div className={`card kpi ${F.margin_pct != null && F.margin_pct < 30 ? 'warn' : ''}`}><div className="label">Margin</div><div className="value">{fmt.pct(F.margin_pct)}</div>
          <div className="sub">{F.cost_not_set ? <><span className="badge amber">cost not set</span> on {F.cost_not_set} line{F.cost_not_set > 1 ? 's' : ''}</> : fmt.money(F.margin, s.currency)}</div></div>}
      </div>
      <div className="card flush" style={{ marginBottom: 16 }}>
        <div className="row" style={{ justifyContent: 'space-between', padding: '14px 18px 0' }}>
          <h2 style={{ margin: 0 }}>Resource loading (mandays per month)</h2>
          <div className="row">
            {canUpload && <input placeholder="Sheet (if several)" value={sheet} onChange={(e) => setSheet(e.target.value)} style={{ width: 150 }} />}
            {canUpload && <label className="btn" title="Forecast template: Class, Role, Location, FTE and days per month; priced from the rate card. Replaces this forecast.">
              Upload forecast<input type="file" accept=".xlsx,.xlsm" hidden onChange={upload} /></label>}
            {!locked && <button className="primary" onClick={() => setAdd(true)}>Add resource</button>}
          </div>
        </div>
        <div className="tablewrap" style={{ marginTop: 10 }}>
          <table>
            <thead><tr><th>Class / role / person</th><th>Team</th><th className="n">Bill/day</th><th className="n">Cost/day</th>
              {months.map((m) => <th key={m} className="n">{fmt.month(m)}</th>)}<th className="n">Days</th><th className="n">Revenue</th><th className="n">Cost</th><th /></tr></thead>
            <tbody>
              {s.forecast_lines.length === 0 && <tr><td colSpan={months.length + 8} className="empty">Add the team that will deliver this SOW.</td></tr>}
              {s.forecast_lines.map((f) => {
                const days = Object.values(f.mandays || {}).reduce((a, x) => a + Number(x || 0), 0)
                const emp = emps?.find((e) => e.id === f.employee_id)
                return (
                  <tr key={f.id}>
                    <td>{f.grade && <span className="badge">{f.grade}</span>} <b>{f.role}</b><div className="small muted">{emp ? emp.name : 'Unnamed'} · {f.location}{f.fte != null && ` · ${fmt.num(f.fte, 2)} FTE`}</div>
                      {['Pending', 'Approved', 'Rejected'].includes(f.rate_status) && <span className={`badge ${f.rate_status === 'Approved' ? 'green' : f.rate_status === 'Rejected' ? 'red' : 'amber'}`}
                        title={`Rate card ${fmt.num(f.standard_rate_day, 0)}/day`}>Below rate card: {f.rate_status === 'Pending' ? 'awaiting Finance' : f.rate_status.toLowerCase()}</span>}</td>
                    <td>{f.team}</td><td className="n">{fmt.num(f.bill_rate_day, 0)}</td><td className="n">{costs && !f.cost_rate_day ? <span className="badge amber">cost not set</span> : c(f.cost_rate_day)}</td>
                    {months.map((m) => <td key={m} className="n">{locked ? (f.mandays?.[m] ?? '') :
                      <input className="inline-input" value={val(f, m)} onChange={(e) => setDraft((d) => ({ ...d, [f.id]: { ...(d[f.id] || {}), [m]: e.target.value } }))}
                        onBlur={(e) => draft[f.id]?.[m] !== undefined && saveCell(f, m, e.target.value)} />}</td>)}
                    <td className="n">{fmt.num(days)}</td><td className="n">{fmt.num(days * f.bill_rate_day, 0)}</td><td className="n">{c(days * f.cost_rate_day)}</td>
                    <td>{!locked && <div className="row"><button className="sm" onClick={() => fill(f)}>Fill</button>
                      <button className="sm danger" onClick={async () => { await act(() => api.del(`/forecast/${f.id}`)); reload() }}>×</button></div>}</td>
                  </tr>
                )
              })}
              {F.months.length > 0 && <tr className="total"><td colSpan={4}>Total</td>
                {months.map((m) => <td key={m} className="n">{fmt.num(F.months.find((x) => x.month === m)?.mandays || 0)}</td>)}
                <td className="n">{fmt.num(F.total_mandays)}</td><td className="n">{fmt.num(F.revenue, 0)}</td><td className="n">{c(F.cost)}</td><td /></tr>}
            </tbody>
          </table>
        </div>
      </div>
      {chart.length > 0 && <div className="card"><h2>{costs ? 'Monthly revenue, cost and margin' : 'Monthly revenue'}</h2>
        <ResponsiveContainer width="100%" height={240}>
          <ComposedChart data={chart}><CartesianGrid stroke="#eef2f7" vertical={false} /><XAxis dataKey="month" tick={{ fontSize: 12 }} />
            <YAxis yAxisId="a" tick={{ fontSize: 12 }} width={56} /><YAxis yAxisId="b" orientation="right" unit="%" tick={{ fontSize: 12 }} width={40} />
            <Tooltip /><Legend wrapperStyle={{ fontSize: 12 }} />
            <Bar yAxisId="a" dataKey="Revenue" fill="#226db4" radius={[3, 3, 0, 0]} />{costs && <Bar yAxisId="a" dataKey="Cost" fill="#f0a020" radius={[3, 3, 0, 0]} />}
            {costs && <Line yAxisId="b" dataKey="Margin %" stroke="#1c2236" strokeWidth={2} />}
          </ComposedChart>
        </ResponsiveContainer></div>}
      {add && <AddResource s={s} rates={rates} emps={emps} onClose={() => { setAdd(false); reload() }} />}
      {rep && <Modal title="Forecast uploaded" wide onClose={() => setRep(null)}>
        <p className="small">Sheet {rep.sheet}: {rep.lines_read} lines read · {rep.lines_created} created · {rep.skipped.length} skipped.
          {rep.applied ? <> Forecast now {fmt.num(rep.total_mandays)} mandays, {fmt.money(rep.total_value, rep.currency)}
            {rep.replaced_lines > 0 && <> (replaced {rep.replaced_lines} lines)</>}.
            Milestones: {rep.milestones.created} created · {rep.milestones.updated} updated{rep.milestones.percent_total != null && <> · {fmt.num(rep.milestones.percent_total, 2)}% of payment</>}.</> : <> {rep.message}</>}</p>
        {rep.skipped.length > 0 && <><h3>Skipped lines</h3><Table rows={rep.skipped} cols={[{ h: 'Row', n: 1, k: 'row' }, { h: 'Reason', k: 'reason' }]} /></>}
        {rep.milestones.skipped.length > 0 && <><h3>Milestones not changed</h3><Table rows={rep.milestones.skipped} cols={[{ h: 'Row', n: 1, k: 'row' }, { h: 'Reason', k: 'reason' }]} /></>}
        {rep.warnings.length > 0 && <><h3>Check</h3><Table rows={rep.warnings} cols={[{ h: 'Row', n: 1, r: (w) => w.row || '' }, { h: 'Message', k: 'message' }]} /></>}
        <div className="modal-actions"><button className="primary" onClick={() => setRep(null)}>Close</button></div>
      </Modal>}
    </>
  )
}

function AddResource({ s, rates, emps, onClose }) {
  const act = useAction()
  const [v, setV] = useState({ location: 'Offshore' })
  const pickRate = (id) => {
    const r = rates.find((x) => x.id === Number(id))
    if (r) setV((o) => ({ ...o, grade: r.grade || null, role: r.role, location: r.location, bill_rate_day: r.bill_rate_day, cost_rate_day: r.cost_rate_day }))
  }
  return (
    <Modal title="Add resource to forecast" onClose={onClose}>
      <div className="form">
        <label className="f full">Pick from rate card<select onChange={(e) => pickRate(e.target.value)} defaultValue="">
          <option value="">— or type below —</option>{(rates || []).map((r) => <option key={r.id} value={r.id}>{r.grade ? `${r.grade} · ` : ''}{r.role} · {r.location} · {r.currency} {r.bill_rate_day}/{r.cost_rate_day}</option>)}</select></label>
        <label className="f">Role<input value={v.role || ''} onChange={(e) => setV({ ...v, role: e.target.value })} /></label>
        <label className="f">Person (optional)<select value={v.employee_id || ''} onChange={(e) => {
          const emp = emps.find((x) => x.id === Number(e.target.value))
          setV({ ...v, employee_id: emp ? emp.id : null })
        }}><option value="">TBD</option>{opts(emps, (e) => `${e.name} · ${e.designation || ''}`).map((o) => <option key={o.v} value={o.v}>{o.l}</option>)}</select></label>
        <label className="f">Team<input value={v.team || ''} onChange={(e) => setV({ ...v, team: e.target.value })} /></label>
        <label className="f">Location<select value={v.location} onChange={(e) => setV({ ...v, location: e.target.value })}><option>Offshore</option><option>Onshore</option><option>UK</option><option>India</option></select></label>
        <label className="f">Bill rate / day ({s.currency})<input type="number" value={v.bill_rate_day ?? ''} onChange={(e) => setV({ ...v, bill_rate_day: Number(e.target.value) })} /></label>
        <label className="f">Cost rate / day ({s.currency})<input type="number" value={v.cost_rate_day ?? ''} onChange={(e) => setV({ ...v, cost_rate_day: Number(e.target.value) })} /></label>
        <label className="f">Mandays per month (prefill)<input type="number" value={v.per_month ?? ''} onChange={(e) => setV({ ...v, per_month: Number(e.target.value) })} /></label>
      </div>
      <div className="modal-actions"><button onClick={onClose}>Cancel</button>
        <button className="primary" disabled={!v.role} onClick={async () => {
          const months = monthsBetween(s.start_date, s.end_date)
          const mandays = v.per_month ? Object.fromEntries(months.map((m) => [m, v.per_month])) : {}
          await act(() => api.post(`/sows/${s.id}/forecast`, { ...v, mandays }), 'Resource added'); onClose()
        }}>Add</button></div>
    </Modal>
  )
}

function MilestonesTab({ s, reload }) {
  const [add, setAdd] = useState(false)
  const act = useAction()
  const nav = useNavigate()
  const total = s.milestones.reduce((a, m) => a + m.amount, 0)
  return (
    <div className="card flush">
      <div className="row" style={{ justifyContent: 'space-between', padding: '14px 18px' }}>
        <span className="muted">Milestones total {fmt.money(total, s.currency)} of SOW value {fmt.money(s.value, s.currency)}</span>
        <button className="primary" onClick={() => setAdd(true)}>Add milestone</button>
      </div>
      <Table rows={s.milestones} empty="No milestones. T&M SOWs are invoiced monthly from reconciled timesheets." cols={[
        { h: 'Milestone', r: (m) => <b>{m.name}</b> }, { h: 'Due', r: (m) => fmt.date(m.due_date) }, { h: 'Amount', n: 1, r: (m) => fmt.money(m.amount, s.currency) },
        { h: 'Status', r: (m) => <Badge s={m.status} /> }, { h: 'Completed', r: (m) => fmt.date(m.completed_on) },
        { h: '', r: (m) => <div className="row">
          {m.status === 'Planned' && <button className="sm primary" onClick={async () => { await act(() => api.post(`/milestones/${m.id}/complete`), 'Completed. It is now ready to invoice.'); reload() }}>Mark complete</button>}
          {m.status === 'Completed' && <button className="sm primary" onClick={() => nav('/invoices')}>Invoice</button>}
          {m.status === 'Planned' && <button className="sm danger" onClick={async () => { await act(() => api.del(`/milestones/${m.id}`)); reload() }}>Delete</button>}
        </div> },
      ]} />
      {add && <FormModal title="Add milestone" onClose={() => setAdd(false)} fields={[{ k: 'name', label: 'Milestone', required: true, full: true },
        { k: 'amount', label: `Amount (${s.currency})`, type: 'number', required: true }, { k: 'due_date', label: 'Due date', type: 'date' }]}
        onSubmit={async (v) => { await act(() => api.post(`/sows/${s.id}/milestones`, v), 'Milestone added'); setAdd(false); reload() }} />}
    </div>
  )
}
