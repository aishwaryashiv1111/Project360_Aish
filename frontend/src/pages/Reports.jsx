import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, ComposedChart, Legend, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api, fmt } from '../api'
import { Badge, Kpi, Table, Tabs, useAction, useApp, useLoad } from '../components/ui'
import { C } from './Dashboard'

export default function Reports() {
  const [year, setYear] = useState(new Date().getFullYear())
  const [tab, setTab] = useState('P&L')
  const { user } = useApp()
  const finance = ['admin', 'management', 'finance', 'pmo'].includes(user.role)
  const [pnl] = useLoad(finance ? `/reports/pnl?year=${year}` : null)
  const [monthly] = useLoad(`/reports/monthly?year=${year}`)
  const [pipe] = useLoad('/reports/pipeline')
  const [rec] = useLoad(finance ? '/reports/receivables' : null)
  const noAccess = (what) => (
    <div className="card empty">
      <b>{what} is visible to Management, Finance and PMO.</b>
      <div style={{ marginTop: 6 }}>You are signed in as {user.name} ({user.title || user.role}). Ask an admin to change your role if you need it.</div>
    </div>
  )
  const [view, setView] = useState('project')
  const act = useAction()
  const cur = pnl?.currency || 'GBP'
  const m = (v) => fmt.money(v, cur)
  const T = pnl?.totals
  return (
    <>
      <div className="page-head">
        <div><h1>Reports &amp; P&amp;L</h1><p>Revenue, cost and margin for management, in {cur} at the configured FX rates.</p></div>
        <div className="row">
          <select value={year} onChange={(e) => setYear(Number(e.target.value))} style={{ width: 110 }}>{[0, 1, 2].map((d) => <option key={d}>{new Date().getFullYear() - d}</option>)}</select>
          {(finance || ['Revenue & cost by month', 'Pipeline'].includes(tab)) && <button onClick={() => api.download(`/reports/export/${{ 'P&L': 'pnl', 'Revenue & cost by month': 'monthly', Pipeline: 'pipeline', Receivables: 'receivables' }[tab]}.csv?year=${year}`, `project360_${tab}.csv`)}>Export CSV</button>}
          {['admin', 'finance', 'pmo'].includes(user.role) && <button className="primary" onClick={() => act(() => api.post('/integrations/zoho-analytics/push', { year }), 'Reporting tables pushed to Zoho Analytics')}>Push to Zoho Analytics</button>}
        </div>
      </div>
      {T && <div className="grid g4" style={{ marginBottom: 16 }}>
        <Kpi label="Revenue invoiced" value={m(T.revenue)} sub={`+ ${m(T.unbilled)} reconciled, unbilled`} />
        <Kpi label="Delivery cost" value={m(T.cost)} sub="from Zoho People timesheets" />
        <Kpi label="Gross margin" value={m(T.margin_incl_unbilled)} sub={`${fmt.pct(T.margin_pct_incl_unbilled)} incl. unbilled · ${fmt.pct(T.margin_pct)} invoiced only`} />
        <Kpi label="Forecast (signed/approved SOWs)" value={m(T.revenue_forecast)} sub={`${fmt.pct(T.margin_pct_forecast)} forecast margin`} />
      </div>}
      <Tabs tabs={['P&L', 'Revenue & cost by month', 'Pipeline', 'Receivables']} on={tab} set={setTab} />
      {tab === 'P&L' && !finance && noAccess('The P&L')}
      {tab === 'Receivables' && !finance && noAccess('Receivables')}
      {tab === 'P&L' && pnl && (
        <div className="card flush">
          <div className="row" style={{ padding: '14px 18px 0' }}>{['project', 'account', 'entity'].map((v) => <button key={v} className={`sm ${view === v ? 'primary' : ''}`} onClick={() => setView(v)}>By {v}</button>)}</div>
          {view === 'project' ? <Table rows={pnl.projects} cols={[
            { h: 'Project', r: (p) => <><Link to={`/projects/${p.project_id}`}>{p.project_code}</Link><div className="small muted">{p.project}</div></> },
            { h: 'Account', k: 'account' }, { h: 'Entity', k: 'entity' }, { h: 'Status', r: (p) => <Badge s={p.status} /> },
            { h: 'Contract', n: 1, r: (p) => m(p.contract_value) }, { h: 'Revenue', n: 1, r: (p) => m(p.revenue) }, { h: 'Unbilled', n: 1, r: (p) => m(p.unbilled) },
            { h: 'Cost', n: 1, r: (p) => m(p.cost) }, { h: 'Margin', n: 1, r: (p) => m(p.margin_incl_unbilled) }, { h: 'Margin %', n: 1, r: (p) => fmt.pct(p.margin_pct_incl_unbilled) },
            { h: 'Fcst rev.', n: 1, r: (p) => m(p.revenue_forecast) }, { h: 'Fcst margin %', n: 1, r: (p) => fmt.pct(p.margin_pct_forecast) }, { h: 'Receivable', n: 1, r: (p) => m(p.receivable) }]}
            foot={<tr className="total"><td colSpan={4}>Total</td><td className="n">{m(T.contract_value)}</td><td className="n">{m(T.revenue)}</td><td className="n">{m(T.unbilled)}</td>
              <td className="n">{m(T.cost)}</td><td className="n">{m(T.margin_incl_unbilled)}</td><td className="n">{fmt.pct(T.margin_pct_incl_unbilled)}</td>
              <td className="n">{m(T.revenue_forecast)}</td><td className="n">{fmt.pct(T.margin_pct_forecast)}</td><td className="n">{m(T.receivable)}</td></tr>} />
            : <Table rows={view === 'account' ? pnl.by_account : pnl.by_entity} cols={[{ h: view === 'account' ? 'Account' : 'Entity', k: view },
              { h: 'Revenue', n: 1, r: (r) => m(r.revenue) }, { h: 'Unbilled', n: 1, r: (r) => m(r.unbilled) }, { h: 'Cost', n: 1, r: (r) => m(r.cost) },
              { h: 'Margin', n: 1, r: (r) => m(r.margin_incl_unbilled) }, { h: 'Margin % (invoiced)', n: 1, r: (r) => fmt.pct(r.margin_pct) },
              { h: 'Forecast revenue', n: 1, r: (r) => m(r.revenue_forecast) }, { h: 'Receivable', n: 1, r: (r) => m(r.receivable) }]} />}
        </div>
      )}
      {tab === 'Revenue & cost by month' && monthly && (
        <>
          <div className="card" style={{ marginBottom: 16 }}>
            <ResponsiveContainer width="100%" height={300}>
              <ComposedChart data={monthly.rows.map((r) => ({ ...r, label: fmt.month(r.month) }))}>
                <CartesianGrid stroke="#eef2f7" vertical={false} /><XAxis dataKey="label" tick={{ fontSize: 12 }} /><YAxis tick={{ fontSize: 12 }} width={60} />
                <Tooltip formatter={(v) => m(v)} /><Legend wrapperStyle={{ fontSize: 12 }} />
                <Bar dataKey="revenue_actual" name="Invoiced" stackId="r" fill={C.revenue} /><Bar dataKey="revenue_unbilled" name="Unbilled" stackId="r" fill={C.unbilled} />
                <Bar dataKey="cost_actual" name="Cost" fill={C.cost} />
                <Line dataKey="revenue_forecast" name="Forecast revenue" stroke={C.forecast} strokeDasharray="5 4" dot={false} strokeWidth={2} />
                <Line dataKey="cost_forecast" name="Forecast cost" stroke="#b45309" strokeDasharray="2 3" dot={false} />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
          <div className="card flush"><Table rows={monthly.rows} cols={[{ h: 'Month', r: (r) => fmt.month(r.month) }, { h: 'Invoiced', n: 1, r: (r) => m(r.revenue_actual) },
            { h: 'Unbilled', n: 1, r: (r) => m(r.revenue_unbilled) }, { h: 'Cost', n: 1, r: (r) => m(r.cost_actual) }, { h: 'Gross margin', n: 1, r: (r) => m(r.gross_margin) },
            { h: 'Forecast revenue', n: 1, r: (r) => m(r.revenue_forecast) }, { h: 'Forecast cost', n: 1, r: (r) => m(r.cost_forecast) }]} /></div>
        </>
      )}
      {tab === 'Pipeline' && pipe && (
        <div className="grid g2">
          <div className="card"><h2>Stages (weighted {m(pipe.weighted_pipeline)} · win rate {fmt.pct(pipe.win_rate)})</h2>
            <ResponsiveContainer width="100%" height={260}><BarChart data={pipe.stages}><CartesianGrid stroke="#eef2f7" vertical={false} />
              <XAxis dataKey="stage" tick={{ fontSize: 11 }} /><YAxis tick={{ fontSize: 12 }} width={60} /><Tooltip formatter={(v) => m(v)} /><Legend wrapperStyle={{ fontSize: 12 }} />
              <Bar dataKey="amount" name="Value" fill={C.forecast} /><Bar dataKey="weighted" name="Weighted" fill={C.revenue} /></BarChart></ResponsiveContainer></div>
          <div className="card flush"><h2>By Account Head</h2><Table rows={pipe.by_account_head} cols={[{ h: 'Account Head', k: 'account_head' },
            { h: 'Open', n: 1, r: (r) => m(r.open) }, { h: 'Won', n: 1, r: (r) => m(r.won) }, { h: 'Won #', n: 1, k: 'count_won' }, { h: 'Lost #', n: 1, k: 'count_lost' }]} /></div>
        </div>
      )}
      {tab === 'Receivables' && rec && (
        <div className="grid g2">
          <div className="card flush"><h2>Aging</h2><Table rows={rec.aging} cols={[{ h: 'Bucket', k: 'bucket' }, { h: 'Amount', n: 1, r: (a) => m(a.amount) }]} /></div>
          <div className="card flush"><h2>Unbilled completed milestones</h2><Table rows={rec.unbilled_milestones} cols={[{ h: 'SOW', k: 'sow_number' }, { h: 'Milestone', k: 'milestone' },
            { h: 'Amount', n: 1, r: (x) => fmt.money(x.amount, x.currency) }]} /></div>
          <div className="card flush"><h2>Open invoices</h2><Table rows={rec.invoices} cols={[{ h: 'Invoice', k: 'number' }, { h: 'Total', n: 1, r: (x) => fmt.money(x.total, x.currency) },
            { h: 'Due', r: (x) => fmt.date(x.due_date) }, { h: 'Overdue', n: 1, r: (x) => `${x.days_overdue} d` }]} /></div>
          <div className="card flush"><h2>POs not yet received</h2><Table rows={rec.pending_pos} cols={[{ h: 'SOW', k: 'sow_number' }, { h: 'Amount', n: 1, r: (x) => fmt.money(x.amount, x.currency) },
            { h: 'Waiting', n: 1, r: (x) => `${x.days_waiting} d` }, { h: 'Follow-up', r: (x) => <span className={x.overdue_follow_up ? 'badge red' : ''}>{fmt.date(x.next_follow_up)}</span> }]} /></div>
        </div>
      )}
    </>
  )
}
