import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, ComposedChart, Legend, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api, fmt } from '../api'
import { Badge, Kpi, Table, Tabs, useAction, useApp, useLoad } from '../components/ui'
import { C } from './Dashboard'

// C-suite reports: company P&L to EBITDA, revenue & margin, forecast, cash & people, monthly pack, finance data.
const TABS = ['Company P&L', 'Revenue & margin', 'Forecast', 'Cash & people', 'Monthly pack', 'Finance data']
const STATUS_TONE = { Actual: 'green', Estimate: 'amber', 'Part actual': 'teal', 'No data': '' }
const SEV = { high: 'red', medium: 'amber', low: '' }
const k = (v) => (Math.abs(v) >= 1000 ? `${Math.round(v / 1000)}k` : Math.round(v))

export default function Executive() {
  const { user } = useApp()
  const [tab, setTab] = useState('Company P&L')
  const [year, setYear] = useState(new Date().getFullYear())
  const canEdit = ['admin', 'finance'].includes(user.role)
  if (!['admin', 'management', 'finance'].includes(user.role)) {
    return <div className="card empty"><b>Executive reports are for Management and Finance.</b></div>
  }
  return (
    <>
      <div className="page-head">
        <div><h1>Executive reports</h1><p>Company P&amp;L to EBITDA, forecast, cash and people, built every night from Zoho Books, Xero, Zoho People and Project 360.</p></div>
        <div className="row">
          {['Company P&L', 'Revenue & margin'].includes(tab) && <select value={year} onChange={(e) => setYear(Number(e.target.value))} style={{ width: 110 }}>
            {[0, 1, 2].map((d) => <option key={d}>{new Date().getFullYear() - d}</option>)}</select>}
        </div>
      </div>
      <Tabs tabs={TABS} on={tab} set={setTab} />
      {tab === 'Company P&L' && <CompanyPnl year={year} />}
      {tab === 'Revenue & margin' && <RevenueMargin year={year} />}
      {tab === 'Forecast' && <Forecast />}
      {tab === 'Cash & people' && <CashPeople />}
      {tab === 'Monthly pack' && <Packs canEdit={canEdit} />}
      {tab === 'Finance data' && <FinanceData canEdit={canEdit} />}
    </>
  )
}

// ---------------------------------------------------------------- company P&L
function CompanyPnl({ year }) {
  const [entity, setEntity] = useState('')
  const [p] = useLoad(`/finance/company-pnl?year=${year}${entity ? `&entity=${entity}` : ''}`)
  if (!p) return <div className="empty">Loading…</div>
  const m = (v) => fmt.money(v, p.currency)
  const months = p.months.filter((r) => r.status !== 'No data' || r.revenue)
  const last = [...months].reverse().find((r) => r.status === 'Actual') || months[months.length - 1]
  const y = p.ytd
  const L = (s) => p.lines.filter((l) => l.section === s)
  const rows = [
    { label: 'Revenue', key: 'revenue', bold: true },
    ...L('direct').map((l) => ({ label: l.label, key: l.key, indent: true })),
    { label: 'Gross margin', key: 'gross_margin', bold: true }, { label: 'Gross margin %', key: 'gross_margin_pct', pct: true },
    ...L('overhead').map((l) => ({ label: l.label, key: l.key, indent: true })),
    { label: 'Total overheads', key: 'overheads', sub: true },
    { label: 'EBITDA', key: 'ebitda', bold: true }, { label: 'EBITDA %', key: 'ebitda_pct', pct: true },
    ...L('below').map((l) => ({ label: l.label, key: l.key, indent: true })),
    { label: 'Net profit', key: 'net_profit', bold: true },
  ]
  const cell = (r, v) => (r.pct ? fmt.pct(v) : m(v))
  return (
    <>
      <div className="grid g4" style={{ marginBottom: 16 }}>
        <Kpi label={`Revenue YTD (${fmt.month(p.through)})`} value={m(y.revenue)} sub={last ? `${fmt.month(last.month)}: ${m(last.revenue)}` : null} />
        <Kpi label="Gross margin YTD" value={m(y.gross_margin)} sub={fmt.pct(y.gross_margin_pct)} />
        <Kpi label="EBITDA YTD" value={m(y.ebitda)} sub={`${fmt.pct(y.ebitda_pct)} of revenue`} warn={y.ebitda < 0} />
        {p.outlook ? <Kpi label={`Full-year outlook ${p.year}`} value={m(p.outlook.revenue)} sub={`EBITDA ${m(p.outlook.ebitda)} · budget revenue ${m(p.outlook.budget_revenue)}`}
          warn={p.outlook.budget_revenue && p.outlook.revenue < p.outlook.budget_revenue} />
          : <Kpi label="Net profit YTD" value={m(y.net_profit)} sub={fmt.pct(y.net_pct)} />}
      </div>
      <div className="card" style={{ marginBottom: 16 }}>
        <div className="row" style={{ justifyContent: 'space-between', marginBottom: 8 }}>
          <h2 style={{ margin: 0 }}>Revenue, costs and EBITDA by month</h2>
          <select value={entity} onChange={(e) => setEntity(e.target.value)} style={{ width: 170 }}>
            <option value="">All entities</option>{['UK', 'US', 'IN', 'AE'].map((e) => <option key={e} value={e}>{e}</option>)}</select>
        </div>
        <ResponsiveContainer width="100%" height={280}>
          <ComposedChart data={months.map((r) => ({ ...r, label: fmt.month(r.month) }))}>
            <CartesianGrid stroke="#eef2f7" vertical={false} /><XAxis dataKey="label" tick={{ fontSize: 12 }} /><YAxis tick={{ fontSize: 12 }} width={56} tickFormatter={k} />
            <Tooltip formatter={(v) => m(v)} /><Legend wrapperStyle={{ fontSize: 12 }} />
            <Bar dataKey="revenue" name="Revenue" fill={C.revenue} />
            <Bar dataKey="direct_costs" name="Direct costs" stackId="c" fill={C.cost} />
            <Bar dataKey="overheads" name="Overheads" stackId="c" fill="#94a3b8" />
            <Line dataKey="ebitda" name="EBITDA" stroke={C.margin} strokeWidth={2} dot />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
      <div className="card flush" style={{ marginBottom: 16 }}>
        <h2>Management P&amp;L {entity ? `· ${entity}` : '· all entities'} ({p.currency})</h2>
        <div className="tablewrap">
          <table className="pl">
            <thead><tr><th />{months.map((r) => <th key={r.month} className="n">{fmt.month(r.month)}<div><Badge s={r.status} tone={STATUS_TONE[r.status]} /></div></th>)}<th className="n">YTD</th></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.key} className={r.bold ? 'total' : r.sub ? 'subtotal' : r.pct ? 'pctrow' : ''}>
                  <td style={r.indent ? { paddingLeft: 26 } : undefined}>{r.label}</td>
                  {months.map((x) => <td key={x.month} className="n">{cell(r, x[r.key])}</td>)}
                  <td className="n"><b>{cell(r, y[r.key])}</b></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="small muted" style={{ padding: '0 18px' }}>
          <b>Actual</b>: from the entity's ledger (Zoho Books / Xero), staff cost split by employee CTC into billable time, bench and support.
          <b> Estimate</b>: current month or ledger not yet available; revenue from Project 360 (invoiced, reconciled or the signed SOW forecast),
          staff from CTC, other costs at the average of the last three closed months.</p>
      </div>
      <div className="grid g2">
        {!entity && <div className="card flush"><h2>By entity (year to date)</h2>
          <Table rows={p.by_entity} cols={[{ h: 'Entity', k: 'entity' }, { h: 'Revenue', n: 1, r: (e) => m(e.revenue) }, { h: 'Gross margin', n: 1, r: (e) => m(e.gross_margin) },
            { h: 'GM %', n: 1, r: (e) => fmt.pct(e.gross_margin_pct) }, { h: 'Overheads', n: 1, r: (e) => m(e.overheads) },
            { h: 'EBITDA', n: 1, r: (e) => m(e.ebitda) }, { h: 'EBITDA %', n: 1, r: (e) => fmt.pct(e.ebitda_pct) }]} /></div>}
        <Checks list={p.checks} />
      </div>
    </>
  )
}

function Checks({ list }) {
  return (
    <div className="card"><h2>Data checks</h2>
      {list.length === 0 ? <div className="muted">All sources agree. Nothing to look at.</div>
        : list.map((c, i) => <div key={i} style={{ marginBottom: 10 }}><Badge s={c.severity} tone={SEV[c.severity]} /> <b>{c.title}</b><div className="small muted">{c.detail}</div></div>)}
    </div>
  )
}

// ---------------------------------------------------------------- revenue & margin
function RevenueMargin({ year }) {
  const [p] = useLoad(`/finance/revenue-margin?year=${year}`)
  const [view, setView] = useState('account')
  if (!p) return <div className="empty">Loading…</div>
  const m = (v) => fmt.money(v, p.currency)
  const T = p.totals
  const rows = { account: p.by_account, service_line: p.by_service_line, entity: p.by_entity }[view]
  const label = { account: 'Account', service_line: 'Service line', entity: 'Entity' }[view]
  const sorted = view === 'project' ? p.projects : [...(rows || [])].sort((a, b) => b.revenue + b.unbilled - a.revenue - a.unbilled)
  return (
    <>
      <div className="grid g4" style={{ marginBottom: 16 }}>
        <Kpi label="Revenue (invoiced + unbilled)" value={m(T.revenue + T.unbilled)} sub={`${m(T.unbilled)} reconciled, not yet invoiced`} />
        <Kpi label="Delivery margin" value={m(T.margin_incl_unbilled)} sub={`${fmt.pct(T.margin_pct_incl_unbilled)} · cost at employee CTC`} />
        <Kpi label="Client concentration" value={fmt.pct(p.concentration.top1_pct)} sub={`${p.concentration.top_client || '—'} · top 5 = ${fmt.pct(p.concentration.top5_pct)}`} warn={p.concentration.top1_pct > 40} />
        <Kpi label="Contracted value (signed SOWs)" value={m(T.contract_value)} sub={`${p.concentration.clients} clients billed this year`} />
      </div>
      <div className="card" style={{ marginBottom: 16 }}>
        <div className="row" style={{ marginBottom: 8 }}>{['account', 'service_line', 'entity', 'project'].map((v) => <button key={v} className={`sm ${view === v ? 'primary' : ''}`} onClick={() => setView(v)}>By {v.replace('_', ' ')}</button>)}</div>
        {view !== 'project' && <ResponsiveContainer width="100%" height={240}>
          <BarChart data={sorted.slice(0, 10).map((r) => ({ name: r[view], revenue: r.revenue + r.unbilled, margin: r.margin_incl_unbilled }))} layout="vertical" margin={{ left: 20 }}>
            <CartesianGrid stroke="#eef2f7" horizontal={false} /><XAxis type="number" tick={{ fontSize: 12 }} tickFormatter={k} /><YAxis type="category" dataKey="name" width={170} tick={{ fontSize: 12 }} />
            <Tooltip formatter={(v) => m(v)} /><Legend wrapperStyle={{ fontSize: 12 }} />
            <Bar dataKey="revenue" name="Revenue" fill={C.revenue} /><Bar dataKey="margin" name="Margin" fill={C.margin} /></BarChart>
        </ResponsiveContainer>}
      </div>
      <div className="card flush">
        {view === 'project' ? <Table rows={p.projects} cols={[
          { h: 'Project', r: (x) => <><Link to={`/projects/${x.project_id}`}>{x.project_code}</Link><div className="small muted">{x.project}</div></> },
          { h: 'Account', k: 'account' }, { h: 'Service line', k: 'service_line' }, { h: 'Revenue', n: 1, r: (x) => m(x.revenue) }, { h: 'Unbilled', n: 1, r: (x) => m(x.unbilled) },
          { h: 'Cost', n: 1, r: (x) => m(x.cost) }, { h: 'Margin', n: 1, r: (x) => m(x.margin_incl_unbilled) }, { h: 'Margin %', n: 1, r: (x) => fmt.pct(x.margin_pct_incl_unbilled) },
          { h: 'Forecast margin %', n: 1, r: (x) => (x.cost_not_set ? <span className="badge amber">cost not set</span> : fmt.pct(x.margin_pct_forecast)) }]} />
          : <Table rows={sorted} cols={[{ h: label, k: view }, { h: 'Revenue', n: 1, r: (r) => m(r.revenue) }, { h: 'Unbilled', n: 1, r: (r) => m(r.unbilled) },
            { h: 'Share', n: 1, r: (r) => fmt.pct(((r.revenue + r.unbilled) / ((T.revenue + T.unbilled) || 1)) * 100) },
            { h: 'Delivery cost', n: 1, r: (r) => m(r.cost) }, { h: 'Margin', n: 1, r: (r) => m(r.margin_incl_unbilled) },
            { h: 'Margin %', n: 1, r: (r) => fmt.pct(r.revenue + r.unbilled ? (r.margin_incl_unbilled / (r.revenue + r.unbilled)) * 100 : 0) },
            { h: 'Forecast revenue', n: 1, r: (r) => m(r.revenue_forecast) }]} />}
        {view !== 'project' && p.cost_by_location?.length > 0 && <p className="small muted" style={{ padding: '0 18px' }}>
          Onshore / offshore delivery cost: {p.cost_by_location.map((x) => `${x.location} ${x.employment_type.toLowerCase()} ${m(x.cost)}`).join(' · ')}</p>}
      </div>
    </>
  )
}

// ---------------------------------------------------------------- forecast
function Forecast() {
  const [f] = useLoad('/finance/forecast?months=12')
  if (!f) return <div className="empty">Loading…</div>
  const m = (v) => fmt.money(v, f.currency)
  const t = f.totals
  return (
    <>
      {f.cost_not_set > 0 && <div className="alert">{f.cost_not_set} forecast line{f.cost_not_set > 1 ? 's have' : ' has'} no day cost (cost not set on the rate card).
        Their delivery cost counts as 0, so EBITDA below is too high until Finance adds the costs.</div>}
      <div className="grid g4" style={{ marginBottom: 16 }}>
        <Kpi label="Run-rate revenue (annualised)" value={m(f.run_rate.revenue_annualised)} sub={`${m(f.run_rate.revenue_month)} a month, last 3 closed months`} />
        <Kpi label="Run-rate EBITDA (annualised)" value={m(f.run_rate.ebitda_annualised)} sub={fmt.pct(f.run_rate.ebitda_pct)} warn={f.run_rate.ebitda_annualised < 0} />
        <Kpi label="Next 12 months revenue" value={m(t.revenue)} sub={`${m(t.revenue_contracted)} contracted · ${m(t.revenue_likely)} likely · ${m(t.revenue_pipeline)} pipeline`} />
        <Kpi label="Next 12 months EBITDA" value={m(t.ebitda)} sub={`${fmt.pct(t.revenue ? (t.ebitda / t.revenue) * 100 : 0)} · overheads ${m(f.assumptions.overheads_per_month)}/month`} warn={t.ebitda < 0} />
      </div>
      <div className="card" style={{ marginBottom: 16 }}>
        <ResponsiveContainer width="100%" height={300}>
          <ComposedChart data={f.months.map((r) => ({ ...r, label: fmt.month(r.month) }))}>
            <CartesianGrid stroke="#eef2f7" vertical={false} /><XAxis dataKey="label" tick={{ fontSize: 12 }} /><YAxis tick={{ fontSize: 12 }} width={56} tickFormatter={k} />
            <Tooltip formatter={(v) => m(v)} /><Legend wrapperStyle={{ fontSize: 12 }} />
            <Bar dataKey="revenue_contracted" name="Contracted (signed SOWs)" stackId="r" fill={C.revenue} />
            <Bar dataKey="revenue_likely" name="Likely (SOW in approval)" stackId="r" fill={C.unbilled} />
            <Bar dataKey="revenue_pipeline" name="Weighted pipeline" stackId="r" fill={C.forecast} />
            <Line dataKey="budget_revenue" name="Budget revenue" stroke="#94a3b8" strokeDasharray="5 4" dot={false} />
            <Line dataKey="ebitda" name="EBITDA" stroke={C.margin} strokeWidth={2} dot />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
      <div className="card flush">
        <Table rows={f.months} cols={[{ h: 'Month', r: (r) => fmt.month(r.month) }, { h: 'Contracted', n: 1, r: (r) => m(r.revenue_contracted) },
          { h: 'Likely', n: 1, r: (r) => m(r.revenue_likely) }, { h: 'Pipeline', n: 1, r: (r) => m(r.revenue_pipeline) }, { h: 'Revenue', n: 1, r: (r) => <b>{m(r.revenue)}</b> },
          { h: 'Delivery cost', n: 1, r: (r) => m(r.delivery_cost) }, { h: 'Bench', n: 1, r: (r) => m(r.bench) }, { h: 'Overheads', n: 1, r: (r) => m(r.overheads) },
          { h: 'EBITDA', n: 1, r: (r) => <b style={{ color: r.ebitda < 0 ? 'var(--red)' : undefined }}>{m(r.ebitda)}</b> }, { h: 'EBITDA %', n: 1, r: (r) => fmt.pct(r.ebitda_pct) },
          { h: 'Budget', n: 1, r: (r) => m(r.budget_revenue) }]}
          foot={<tr className="total"><td>Total</td>{['revenue_contracted', 'revenue_likely', 'revenue_pipeline', 'revenue', 'delivery_cost', 'bench', 'overheads', 'ebitda'].map((x) => <td key={x} className="n">{m(t[x])}</td>)}
            <td className="n">{fmt.pct(t.revenue ? (t.ebitda / t.revenue) * 100 : 0)}</td><td className="n">{m(t.budget_revenue)}</td></tr>} />
        <p className="small muted" style={{ padding: '0 18px' }}>
          Contracted = forecast lines of signed SOWs; likely = SOWs approved or with the client; pipeline = open deals × probability, spread over {f.assumptions.pipeline_spread_months} months
          from expected close at {fmt.pct(f.assumptions.pipeline_margin_pct)} delivery margin. Bench and overheads at the average of {f.assumptions.based_on_months.map(fmt.month).join(', ') || 'no closed months yet'}.</p>
      </div>
    </>
  )
}

// ---------------------------------------------------------------- cash & people
function CashPeople() {
  const [c] = useLoad('/finance/cash-people')
  if (!c) return <div className="empty">Loading…</div>
  const m = (v) => fmt.money(v, c.currency)
  const r = c.receivables, s = c.staff_cost_last_month, h = c.headcount_total
  return (
    <>
      <div className="grid g4" style={{ marginBottom: 16 }}>
        <Kpi label="Receivables" value={m(r.total)} sub={`${m(r.overdue)} overdue · DSO ${fmt.num(r.dso_days, 0)} days`} warn={r.overdue > 0} />
        <Kpi label="Waiting on client POs" value={`${r.pending_pos}`} sub={`${m(r.pending_po_value)} · ${r.unbilled_milestones} completed milestones not invoiced`} warn={r.unbilled_milestones > 0} />
        <Kpi label="Headcount" value={`${h.delivery + h.support + h.contractors}`} sub={`${h.delivery} delivery · ${h.support} support · ${h.contractors} contractors`} />
        <Kpi label={`Bench cost ${fmt.month(s.month)}`} value={m(s.bench)} sub={`${fmt.pct(s.bench_pct)} of delivery staff cost · utilisation ${fmt.pct(c.utilisation.last_month)}`} warn={s.bench_pct > 15} />
      </div>
      <div className="grid g2" style={{ marginBottom: 16 }}>
        <div className="card"><h2>Billed and collected</h2>
          <ResponsiveContainer width="100%" height={240}>
            <BarChart data={c.cash.map((x) => ({ ...x, label: fmt.month(x.month) }))}><CartesianGrid stroke="#eef2f7" vertical={false} />
              <XAxis dataKey="label" tick={{ fontSize: 11 }} /><YAxis tick={{ fontSize: 12 }} width={50} tickFormatter={k} /><Tooltip formatter={(v) => m(v)} /><Legend wrapperStyle={{ fontSize: 12 }} />
              <Bar dataKey="billed" name="Billed" fill={C.revenue} /><Bar dataKey="collected" name="Collected" fill="#16a34a" /></BarChart>
          </ResponsiveContainer></div>
        <div className="card flush"><h2>Receivables ageing</h2>
          <Table rows={r.aging} cols={[{ h: 'Bucket', k: 'bucket' }, { h: 'Amount', n: 1, r: (a) => m(a.amount) }]} /></div>
      </div>
      <div className="grid g2">
        <div className="card flush"><h2>Headcount by entity</h2>
          <Table rows={c.headcount} cols={[{ h: 'Entity', k: 'entity' }, { h: 'Delivery', n: 1, k: 'delivery' }, { h: 'Support', n: 1, k: 'support' },
            { h: 'Contractors', n: 1, k: 'contractors' }, { h: 'Total', n: 1, r: (x) => <b>{x.total}</b> }]} /></div>
        <div className="card"><h2>People economics</h2>
          <div className="meta">
            <div><span>Utilisation this month</span><b>{fmt.pct(c.utilisation.this_month)}</b></div>
            <div><span>Utilisation last month</span><b>{fmt.pct(c.utilisation.last_month)}</b></div>
            <div><span>Revenue per delivery head (annualised)</span><b>{m(c.revenue_per_delivery_head)}</b></div>
            <div><span>Billable staff cost {fmt.month(s.month)}</span><b>{m(s.delivery_staff)}</b></div>
            <div><span>Bench cost {fmt.month(s.month)}</span><b>{m(s.bench)}</b></div>
            <div><span>Support staff cost {fmt.month(s.month)}</span><b>{m(s.support_staff)}</b></div>
          </div>
          <p className="small muted">Staff cost uses each employee's monthly CTC. Bench = CTC of delivery staff for days not billed to a SOW.</p></div>
      </div>
    </>
  )
}

// ---------------------------------------------------------------- monthly pack
function Packs({ canEdit }) {
  const [d, reload] = useLoad('/finance/packs')
  const act = useAction()
  const prev = (() => { const x = new Date(); x.setDate(1); x.setMonth(x.getMonth() - 1); return x.toISOString().slice(0, 7) })()
  const [month, setMonth] = useState(prev)
  if (!d) return <div className="empty">Loading…</div>
  return (
    <>
      <div className={`alert ${d.smtp ? 'ok' : 'info'}`}>
        The pack for last month (PDF to read, Excel to work with) is built and emailed automatically on working day {d.schedule.working_day} of each month.
        Next run: <b>{fmt.date(d.schedule.next_run)}</b>. Recipients: {d.recipients.length ? d.recipients.join(', ') : 'none yet (Management users and PACK_RECIPIENTS)'}.
        {!d.smtp && <> Email is not set up (SMTP), so packs are kept here to download.</>}
      </div>
      {canEdit && <div className="card row" style={{ marginBottom: 16 }}>
        <span className="muted">Build a pack now for</span><input type="month" value={month} onChange={(e) => setMonth(e.target.value)} style={{ width: 170 }} />
        <button onClick={async () => { await act(() => api.post(`/finance/packs/${month}`, { send: false }), 'Pack built'); reload() }}>Build</button>
        <button className="primary" onClick={async () => { await act(() => api.post(`/finance/packs/${month}`, { send: true }), 'Pack built and sent'); reload() }}>Build and email</button>
      </div>}
      <div className="card flush"><Table rows={d.packs} empty="No packs yet. The first one is built on the next run." cols={[
        { h: 'Month', r: (p) => fmt.month(p.month) }, { h: 'Built', r: (p) => new Date(p.created_at + 'Z').toLocaleString('en-GB', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }) },
        { h: 'How', r: (p) => (p.trigger === 'schedule' ? 'Automatic' : 'On request') }, { h: 'Status', r: (p) => <Badge s={p.status} tone={{ Sent: 'green', Failed: 'red' }[p.status] || 'amber'} /> },
        { h: 'Detail', r: (p) => <span className="small">{p.detail}</span> },
        { h: '', r: (p) => <div className="row" style={{ justifyContent: 'flex-end' }}>
          <button className="sm" onClick={() => api.download(`/finance/packs/${p.id}/file.pdf`, `Sandhata_C-suite_pack_${p.month}.pdf`)}>PDF</button>
          <button className="sm" onClick={() => api.download(`/finance/packs/${p.id}/file.xlsx`, `Sandhata_C-suite_pack_${p.month}.xlsx`)}>Excel</button></div> }]} /></div>
    </>
  )
}

// ---------------------------------------------------------------- finance data (sources and one-time mapping)
function FinanceData({ canEdit }) {
  const [s, reloadS] = useLoad('/finance/data-status')
  const [accts, reloadA] = useLoad('/finance/gl-accounts')
  const [cats] = useLoad('/finance/categories')
  const [onlyGuessed, setOnlyGuessed] = useState(false)
  const act = useAction()
  const { toast } = useApp()
  if (!s) return <div className="empty">Loading…</div>
  const upload = (path, what) => (e) => {
    const f = e.target.files[0]
    e.target.value = ''
    if (!f) return
    act(() => api.upload(path, f)).then((r) => { if (r) { toast(`${what}: ${r.lines ?? r.saved} rows saved${r.unknown_employees?.length ? ` · unknown: ${r.unknown_employees.join(', ')}` : ''}`); reloadS(); reloadA() } })
  }
  const shown = (accts || []).filter((a) => !onlyGuessed || a.guessed)
  return (
    <>
      <div className={`alert ${s.mode === 'live' ? 'ok' : 'info'}`}>
        {s.mode === 'live' ? 'Zoho Books and Xero are read every night (last 12 months, so late postings are picked up).'
          : 'Accounting is in mock mode: the ledger is simulated from Project 360 data until Zoho Books / Xero credentials are added.'}
        {' '}Staff CTC: {s.ctc_coverage.with_ctc} of {s.ctc_coverage.employees} employees.
      </div>
      <div className="card flush" style={{ marginBottom: 16 }}>
        <div className="row" style={{ justifyContent: 'space-between', padding: '14px 18px 0' }}><h2 style={{ margin: 0, padding: 0 }}>Ledger by entity and month</h2>
          {canEdit && <div className="row">
            <button onClick={async () => { await act(() => api.post('/finance/ledger/sync', {}), 'Ledger synced'); reloadS(); reloadA() }}>Sync now</button>
            <label className="btn">Upload ledger CSV<input type="file" accept=".csv" hidden onChange={upload('/finance/ledger/upload', 'Ledger')} /></label>
            <label className="btn">Upload payroll CTC CSV<input type="file" accept=".csv" hidden onChange={upload('/finance/payroll/upload', 'Payroll')} /></label>
          </div>}</div>
        <div className="tablewrap"><table>
          <thead><tr><th>Entity</th><th>System</th>{s.months.map((m) => <th key={m} className="n">{fmt.month(m)}</th>)}</tr></thead>
          <tbody>{s.ledger.map((e) => <tr key={e.entity}><td><b>{e.entity}</b></td><td>{{ zoho_books: 'Zoho Books', xero: 'Xero', none: 'Upload' }[e.system] || e.system}</td>
            {s.months.map((m) => { const c = e.months[m]; return <td key={m} className="n" title={c ? `${c.lines} accounts · ${c.source} · ${c.synced_at}` : 'no ledger'}>{c ? <Badge s={c.source === 'upload' ? 'Upload' : '✓'} tone={c.source === 'upload' ? 'amber' : 'green'} /> : <span className="muted">·</span>}</td> })}</tr>)}</tbody>
        </table></div>
        <p className="small muted" style={{ padding: '0 18px' }}>Ledger CSV columns: entity, month (YYYY-MM), account_code, account_name, account_type, amount, currency. Payroll CSV: emp_code, month, ctc (monthly cost to company), currency.
          Uploaded figures are used only where the nightly sync has nothing for that entity and month. A CTC carries forward until a new one is uploaded or synced from Zoho People.</p>
      </div>
      <div className="card flush">
        <div className="row" style={{ justifyContent: 'space-between', padding: '14px 18px 0' }}><h2 style={{ margin: 0, padding: 0 }}>GL mapping</h2>
          <label className="small" style={{ display: 'inline-flex', alignItems: 'center', gap: 6, whiteSpace: 'nowrap' }}><input type="checkbox" style={{ width: 'auto' }} checked={onlyGuessed} onChange={(e) => setOnlyGuessed(e.target.checked)} />Only accounts mapped by guess</label></div>
        <Table rows={shown} empty="No GL accounts yet: they appear after the first sync or upload." cols={[
          { h: 'Account', r: (a) => <>{a.account_name}<div className="small muted">{a.account_code} · {a.account_type || '—'}</div></> },
          { h: 'Entities', r: (a) => a.entities.join(', ') },
          { h: 'Category', r: (a) => canEdit && cats ? <select value={a.category} style={{ width: 240 }}
            onChange={async (e) => { await act(() => api.put('/finance/gl-accounts', { account_code: a.account_code, account_name: a.account_name, category: e.target.value }), 'Mapping saved'); reloadA() }}>
            {Object.entries(cats.categories).map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select> : (cats?.categories[a.category] || a.category) },
          { h: '', r: (a) => (a.mapped ? <Badge s="Confirmed" tone="green" /> : a.guessed ? <Badge s="Guessed" tone="amber" /> : <Badge s="Automatic" />) }]} />
        <p className="small muted" style={{ padding: '0 18px' }}>Each account is mapped once; new accounts are mapped automatically from their type and name. Confirm or change the ones marked Guessed.</p>
      </div>
    </>
  )
}
