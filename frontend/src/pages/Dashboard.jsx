import { Bar, BarChart, CartesianGrid, Legend, Line, ComposedChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Link } from 'react-router-dom'
import { fmt } from '../api'
import { Badge, Kpi, Table, useLoad } from '../components/ui'

export const C = { revenue: '#0f766e', unbilled: '#5eead4', cost: '#f59e0b', forecast: '#2563eb', margin: '#0b1f3a' }
const k = (v) => `${Math.round(v / 1000)}k`

export default function Dashboard() {
  const year = new Date().getFullYear()
  const [d] = useLoad(`/reports/dashboard?year=${year}`)
  const [ex] = useLoad('/exceptions')
  const [aps] = useLoad('/approvals')
  if (!d) return <div className="empty">Loading dashboard…</div>
  const K = d.kpis
  const m = (v) => fmt.money(v, d.currency)
  if (d.restricted) return <SalesDashboard d={d} m={m} />
  const chart = d.monthly.map((r) => ({ month: fmt.month(r.month), Billed: r.revenue_actual, Unbilled: r.revenue_unbilled, Cost: r.cost_actual, 'Forecast revenue': r.revenue_forecast }))
  return (
    <>
      <div className="page-head">
        <div><h1>Management dashboard</h1><p>{year} year to date · all figures in {d.currency}</p></div>
        <Link to="/reports"><button>Open full P&amp;L</button></Link>
      </div>
      <div className="grid g4" style={{ marginBottom: 16 }}>
        <Kpi label="Revenue (invoiced)" value={m(K.revenue_ytd)} sub={`+ ${m(K.unbilled_wip)} reconciled, not yet billed`} />
        <Kpi label="Delivery cost (timesheets)" value={m(K.cost_ytd)} sub="actual days × employee day cost" />
        <Kpi label="Gross margin" value={fmt.pct(K.margin_pct_incl_unbilled)} sub={`${fmt.pct(K.margin_pct_ytd)} on invoiced revenue only`} />
        <Kpi label="Receivables" value={m(K.receivables)} sub="submitted, not yet paid" />
        <Kpi label="Open pipeline" value={m(K.open_pipeline)} sub={`${m(K.weighted_pipeline)} weighted · win rate ${fmt.pct(K.win_rate)}`} />
        <Kpi label="New PMO intakes" value={K.new_intakes} sub="closed-won deals awaiting PMO" warn={K.new_intakes > 0} />
        <Kpi label="POs awaiting client" value={K.pos_pending} sub={`${K.po_follow_ups_overdue} follow-up(s) overdue`} warn={K.po_follow_ups_overdue > 0} />
        <Kpi label="Active projects" value={K.active_projects} sub={`${K.sows_in_review} SOW(s) in approval / with client`} />
        <Kpi label="Utilisation (this month)" value={fmt.pct(K.utilisation_pct)} sub="billable ÷ available days" warn={K.utilisation_pct < 75} />
        <Kpi label="DSO" value={`${fmt.num(K.dso_days, 0)} days`} sub="days sales outstanding, 90-day basis" />
        <Link to="/exceptions" className="kpi-link"><Kpi label="Exceptions" value={ex ? ex.summary.total : '…'} sub={ex ? `${ex.summary.high} high severity` : ''} warn={ex?.summary.high > 0} /></Link>
        <Link to="/approvals" className="kpi-link"><Kpi label="Approvals waiting" value={aps ? aps.length : '…'} sub="rates, PO changes, write-offs" warn={aps?.length > 0} /></Link>
      </div>
      <div className="grid g3" style={{ gridTemplateColumns: '2fr 1fr', marginBottom: 16 }}>
        <div className="card">
          <h2>Revenue vs cost by month</h2>
          <ResponsiveContainer width="100%" height={280}>
            <ComposedChart data={chart} margin={{ left: 0, right: 8 }}>
              <CartesianGrid stroke="#eef2f7" vertical={false} />
              <XAxis dataKey="month" tick={{ fontSize: 12 }} />
              <YAxis tickFormatter={k} tick={{ fontSize: 12 }} width={48} />
              <Tooltip formatter={(v) => m(v)} />
              <Legend wrapperStyle={{ fontSize: 12 }} />
              <Bar dataKey="Billed" stackId="r" fill={C.revenue} />
              <Bar dataKey="Unbilled" stackId="r" fill={C.unbilled} radius={[3, 3, 0, 0]} />
              <Bar dataKey="Cost" fill={C.cost} radius={[3, 3, 0, 0]} />
              <Line dataKey="Forecast revenue" stroke={C.forecast} strokeWidth={2} dot={false} strokeDasharray="5 4" />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
        <div className="card">
          <h2>Pipeline by stage</h2>
          <ResponsiveContainer width="100%" height={280}>
            <BarChart data={d.pipeline} layout="vertical" margin={{ left: 10 }}>
              <XAxis type="number" tickFormatter={k} tick={{ fontSize: 11 }} />
              <YAxis type="category" dataKey="stage" width={104} tick={{ fontSize: 12 }} />
              <Tooltip formatter={(v) => m(v)} />
              <Bar dataKey="amount" name="Value" fill={C.forecast} radius={[0, 3, 3, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>
      <div className="grid" style={{ gridTemplateColumns: '2fr 1fr' }}>
        <div className="card flush">
          <h2>Project P&amp;L ({year})</h2>
          <Table rows={d.top_projects} cols={[
            { h: 'Project', r: (p) => <Link to={`/projects/${p.project_id}`}>{p.project}</Link> },
            { h: 'Account', k: 'account' },
            { h: 'Status', r: (p) => <Badge s={p.status} /> },
            { h: 'Revenue', n: 1, r: (p) => m(p.revenue) },
            { h: 'Unbilled', n: 1, r: (p) => m(p.unbilled) },
            { h: 'Cost', n: 1, r: (p) => m(p.cost) },
            { h: 'Margin', n: 1, r: (p) => fmt.pct(p.margin_pct_incl_unbilled) },
          ]} />
        </div>
        <div className="card flush">
          <h2>Receivables aging</h2>
          <Table rows={d.aging} cols={[{ h: 'Bucket', k: 'bucket' }, { h: 'Amount', n: 1, r: (a) => m(a.amount) }]} />
        </div>
      </div>
    </>
  )
}

function SalesDashboard({ d, m }) {
  const K = d.kpis
  return (
    <>
      <div className="page-head"><div><h1>Dashboard</h1><p>Pipeline and delivery status · company financials are visible to Management, Finance and PMO</p></div>
        <Link to="/deals"><button className="primary">Open deals</button></Link></div>
      <div className="grid g4" style={{ marginBottom: 16 }}>
        <Kpi label="Open pipeline" value={m(K.open_pipeline)} sub={`${m(K.weighted_pipeline)} weighted`} />
        <Kpi label="Win rate" value={fmt.pct(K.win_rate)} />
        <Kpi label="Closed-won awaiting PMO" value={K.new_intakes} warn={K.new_intakes > 0} />
        <Kpi label="POs awaiting client" value={K.pos_pending} sub={`${K.po_follow_ups_overdue} follow-up(s) overdue`} warn={K.po_follow_ups_overdue > 0} />
      </div>
      <div className="card"><h2>Pipeline by stage</h2>
        <ResponsiveContainer width="100%" height={300}>
          <BarChart data={d.pipeline}><CartesianGrid stroke="#eef2f7" vertical={false} /><XAxis dataKey="stage" tick={{ fontSize: 12 }} />
            <YAxis tickFormatter={k} tick={{ fontSize: 12 }} width={48} /><Tooltip formatter={(v) => m(v)} />
            <Bar dataKey="amount" name="Value" fill={C.forecast} radius={[3, 3, 0, 0]} /></BarChart>
        </ResponsiveContainer></div>
    </>
  )
}
