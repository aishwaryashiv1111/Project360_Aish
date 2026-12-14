import { useEffect, useState } from 'react'
import { api, fmt, lastMonth } from '../api'
import { Badge, Flow, FormModal, Kpi, Table, Tabs, opts, useAction, useApp, useLoad } from '../components/ui'

const RECON_FLOW = ['Draft', 'SOW Lead Reviewed', 'PMO Lead Reviewed', 'Approved']
const NEXT_BY = { Draft: 'SOW Lead', 'SOW Lead Reviewed': 'PMO Lead', 'PMO Lead Reviewed': 'PMO Head' }

export default function Timesheets() {
  const [tab, setTab] = useState('Month-end reconciliation')
  return (
    <>
      <div className="page-head"><div><h1>Timesheets &amp; reconciliation</h1>
        <p>Pull the Consolidated Timesheet Report from Zoho, map it to SOWs automatically, check it against the roster and forecast, review, then invoice.</p></div></div>
      <Tabs tabs={['Month-end reconciliation', 'Timesheets (CTR)', 'Account roster', 'Job code mapping', 'Holidays & leave']} on={tab} set={setTab} />
      {tab === 'Month-end reconciliation' && <Recon />}
      {tab === 'Timesheets (CTR)' && <Ctr />}
      {tab === 'Account roster' && <Roster />}
      {tab === 'Job code mapping' && <JobCodes />}
      {tab === 'Holidays & leave' && <HolidaysLeave />}
    </>
  )
}

function Recon() {
  const [list, reloadList] = useLoad('/reconciliations')
  const [accounts] = useLoad('/crm/accounts')
  const [sel, setSel] = useState(null)
  const [acc, setAcc] = useState('')
  const [month, setMonth] = useState(lastMonth())
  const act = useAction()
  useEffect(() => { if (!sel && list?.length) setSel(list[0].id) }, [list, sel])
  const build = async () => {
    const r = await act(() => api.post('/reconciliations/build', { account_id: Number(acc), month }), 'Reconciliation built')
    setSel(r.id); reloadList()
  }
  return (
    <>
      <div className="card" style={{ marginBottom: 16 }}>
        <div className="row">
          <select value={acc} onChange={(e) => setAcc(e.target.value)} style={{ width: 240 }}><option value="">Client account…</option>
            {opts(accounts).map((o) => <option key={o.v} value={o.v}>{o.l}</option>)}</select>
          <input type="month" value={month} onChange={(e) => setMonth(e.target.value)} style={{ width: 170 }} />
          <button className="primary" disabled={!acc} onClick={build}>Build / rebuild reconciliation</button>
          <span className="muted small">Tip: sync timesheets first (Timesheets tab) so the CTR is current.</span>
        </div>
      </div>
      <div className="grid" style={{ gridTemplateColumns: '300px 1fr', alignItems: 'start' }}>
        <div className="card flush">
          <Table rows={list} onRow={(r) => setSel(r.id)} cols={[
            { h: 'Account / month', r: (r) => <div style={{ fontWeight: sel === r.id ? 700 : 400 }}>{r.account}<div className="small muted">{fmt.month(r.month)}</div></div> },
            { h: 'Status', r: (r) => <Badge s={r.status} /> }]} />
        </div>
        {sel ? <ReconDetail id={sel} onChange={reloadList} key={sel} /> : <div className="card empty">Build a reconciliation to start.</div>}
      </div>
    </>
  )
}

function ReconDetail({ id, onChange }) {
  const [r, reload] = useLoad(`/reconciliations/${id}`)
  const [tab, setTab] = useState('Exceptions')
  const [comment, setComment] = useState('')
  const { user } = useApp()
  const act = useAction()
  if (!r) return <div className="card empty">Loading…</div>
  const s = r.snapshot, ex = s.exceptions, T = s.totals
  const review = async (reject) => {
    await act(() => api.post(`/reconciliations/${id}/review`, { comment, reject }), reject ? 'Sent back to Draft' : 'Review recorded')
    setComment(''); reload(); onChange()
  }
  const exCount = Object.values(ex).reduce((a, x) => a + x.length, 0)
  return (
    <div>
      <div className="card" style={{ marginBottom: 16 }}>
        <div className="row" style={{ justifyContent: 'space-between' }}>
          <h2 style={{ margin: 0 }}>{r.account} · {fmt.month(r.month)}</h2>
          <span className="muted small">Built {new Date(s.built_at).toLocaleString('en-GB')} · {s.auto_mapped_lines} CTR lines auto-mapped to SOWs on this build</span>
        </div>
        <Flow steps={RECON_FLOW} current={r.status} />
        {r.status !== 'Approved' ? (
          <div className="row">
            <input placeholder="Review comment" value={comment} onChange={(e) => setComment(e.target.value)} style={{ flex: 1 }} />
            <button className="primary" onClick={() => review(false)}>Sign off as {NEXT_BY[r.status]}</button>
            {r.status !== 'Draft' && <button onClick={() => review(true)}>Send back</button>}
          </div>
        ) : <div className="alert ok" style={{ margin: 0 }}>Approved by PMO Head. T&amp;M invoices for this month can now be raised from Invoicing.
          {(user.role === 'admin' || user.title === 'PMO Head') && <button className="sm" style={{ marginLeft: 10 }} onClick={async () => { await act(() => api.post(`/reconciliations/${id}/reopen`, {}), 'Reopened'); reload(); onChange() }}>Reopen</button>}</div>}
        <p className="small muted" style={{ marginBottom: 0 }}>Your title: <b>{user.title || user.role}</b>. Sign-off order is SOW Lead → PMO Lead → PMO Head.</p>
      </div>
      <div className="grid g4" style={{ marginBottom: 16 }}>
        <Kpi label="Forecast mandays" value={fmt.num(T.forecast_days)} />
        <Kpi label="Actual mandays" value={fmt.num(T.actual_days)} sub={`${T.actual_days - T.forecast_days >= 0 ? '+' : ''}${fmt.num(T.actual_days - T.forecast_days)} vs forecast`} />
        <Kpi label="Invoiceable value" value={fmt.num(T.invoiceable_value, 0)} sub="actual days × SOW day rate" />
        <Kpi label="Exceptions" value={exCount} warn={exCount > 0} sub={`cost ${fmt.num(T.cost, 0)}`} />
      </div>
      <Tabs tabs={['Exceptions', 'Forecast vs actual', 'By SOW', 'Review trail']} on={tab} set={setTab} />
      {tab === 'Exceptions' && (
        <div className="grid g2">
          <div className="card flush"><h2>Timesheet defaulters ({ex.defaulters.length})</h2>
            <Table rows={ex.defaulters} empty="Everyone has logged all expected days" cols={[{ h: 'Staff', r: (d) => <>{d.staff_name}<div className="small muted">{d.emp_code}</div></> },
              { h: 'Expected', n: 1, k: 'expected_days' }, { h: 'Logged', n: 1, k: 'logged_days' },
              { h: 'Missing dates', r: (d) => <span className="small">{d.missing_dates.map((x) => x.slice(8)).join(', ')}</span> }]} /></div>
          <div className="card flush"><h2>Unmapped job codes ({ex.unmapped_job_codes.length})</h2>
            <Table rows={ex.unmapped_job_codes} empty="All job codes map to a SOW" cols={[{ h: 'Job code', r: (u) => <span className="mono">{u.job_code}</span> },
              { h: 'Description', k: 'project_description' }, { h: 'Days', n: 1, r: (u) => u.days ?? '' }, { h: 'Hours', n: 1, k: 'hours' }, { h: 'Staff', r: (u) => u.staff.join(', ') }]} />
            {ex.unmapped_job_codes.length > 0 && <p className="small muted" style={{ padding: '0 18px' }}>Add them under Job code mapping, then rebuild.</p>}</div>
          {(ex.unapproved_time || []).length > 0 && <div className="card flush"><h2>Days not approved ({ex.unapproved_time.length})</h2>
            <Table rows={ex.unapproved_time} cols={[{ h: 'Staff', r: (d) => <>{d.staff_name}<div className="small muted">{d.emp_code}</div></> },
              { h: 'SOW', k: 'sow_number' }, { h: 'Status', r: (d) => <Badge s={d.status} tone="amber" /> }, { h: 'Days', n: 1, k: 'days' }]} />
            <p className="small muted" style={{ padding: '0 18px' }}>Not billed until approved in Zoho. Chase the approving manager, upload again, then rebuild.</p></div>}
          <div className="card flush"><h2>On roster, missing from CTR ({ex.missing_from_ctr.length})</h2>
            <Table rows={ex.missing_from_ctr} empty="Every rostered person appears in the CTR" cols={[{ h: 'Staff', k: 'staff_name' }, { h: 'Code', k: 'emp_code' }, { h: 'Team', k: 'team' }]} /></div>
          <div className="card flush"><h2>In CTR, not on roster ({ex.not_on_roster.length})</h2>
            <Table rows={ex.not_on_roster} empty="No unexpected staff" cols={[{ h: 'Staff', k: 'staff_name' }, { h: 'Code', k: 'emp_code' }]} /></div>
          {ex.lines_without_rate.length > 0 && <div className="card flush"><h2>Days with no SOW rate ({ex.lines_without_rate.length})</h2>
            <Table rows={ex.lines_without_rate} cols={[{ h: 'Staff', k: 'staff_name' }, { h: 'SOW', k: 'sow_number' }]} />
            <p className="small muted" style={{ padding: '0 18px' }}>Add the person to the SOW’s resource forecast so their days can be billed.</p></div>}
        </div>
      )}
      {tab === 'Forecast vs actual' && <div className="card flush"><Table rows={s.lines} cols={[
        { h: 'Staff', r: (l) => <>{l.staff_name}<div className="small muted">{l.emp_code} · {l.role || 'no forecast line'}</div></> },
        { h: 'SOW / team', r: (l) => <>{l.sow_number}<div className="small muted">{l.team}</div></> },
        { h: 'Working days', n: 1, k: 'working_days' }, { h: 'Holidays', n: 1, k: 'holidays' }, { h: 'Leave', n: 1, k: 'leave_days' },
        { h: 'Forecast', n: 1, k: 'forecast_days' }, { h: 'Actual', n: 1, k: 'actual_days' },
        { h: 'Not approved', n: 1, r: (l) => l.unapproved_days ? <span title={`Pending ${l.pending_days} · Not Submitted ${l.not_submitted_days}`} style={{ color: 'var(--amber)' }}>{l.unapproved_days}</span> : '' },
        { h: 'Variance', n: 1, r: (l) => <span style={{ color: l.variance_days < 0 ? 'var(--red)' : l.variance_days > 0 ? 'var(--amber)' : undefined }}>{l.variance_days > 0 ? '+' : ''}{l.variance_days}</span> },
        { h: 'Rate', n: 1, r: (l) => fmt.num(l.bill_rate_day, 0) }, { h: 'Invoiceable', n: 1, r: (l) => fmt.num(l.invoiceable_value, 0) },
        { h: 'Approver', r: (l) => <span className="small">{l.approving_managers.join(', ')}</span> }]} /></div>}
      {tab === 'By SOW' && <div className="card flush"><Table rows={s.sow_summary} cols={[{ h: 'SOW', r: (x) => <b>{x.sow_number}</b> }, { h: 'Title', k: 'title' },
        { h: 'Forecast days', n: 1, k: 'forecast_days' }, { h: 'Actual days', n: 1, k: 'actual_days' },
        { h: 'Invoiceable', n: 1, r: (x) => fmt.money(x.invoiceable_value, x.currency) }, { h: 'Cost', n: 1, r: (x) => fmt.money(x.cost, x.currency) },
        { h: 'Margin', n: 1, r: (x) => fmt.money(x.margin, x.currency) }]} /></div>}
      {tab === 'Review trail' && <div className="card flush"><Table rows={[...r.reviews].reverse()} cols={[{ h: 'When', r: (x) => x.at ? new Date(x.at).toLocaleString('en-GB') : '' },
        { h: 'Action', k: 'action' }, { h: 'By', r: (x) => x.by ? `${x.by}${x.title ? ` (${x.title})` : ''}` : 'System' }, { h: 'Comment', k: 'comment' }]} /></div>}
    </div>
  )
}

function Ctr() {
  const [month, setMonth] = useState(lastMonth())
  const [onlyUnmapped, setOnly] = useState(false)
  const [rows, reload] = useLoad(`/timesheets?month=${month}${onlyUnmapped ? '&unmapped=true' : ''}`)
  const [busy, setBusy] = useState(false)
  const act = useAction()
  const { toast } = useApp()
  const sync = async (source) => {
    setBusy(true)
    try { const r = await act(() => api.post('/timesheets/sync', { month, source })); showMsg(r); reload() } finally { setBusy(false) }
  }
  const uploadRef = async (e, path, what) => {
    const f = e.target.files[0]; e.target.value = ''; if (!f) return
    const r = await act(() => api.upload(path, f)); if (!r) return
    const skipped = r.skipped.length ? ` · ${r.skipped.length} skipped (${r.skipped.slice(0, 3).map((s) => `row ${s.row}: ${s.reason}`).join('; ')}${r.skipped.length > 3 ? '; …' : ''})` : ''
    toast(`${what} uploaded: ${r.rows} rows · ${r.created} new · ${r.updated} updated${skipped}`)
  }
  const timelogMsg = (r) => {
    const st = Object.entries(r.days_by_status).map(([k, v]) => `${k} ${fmt.num(v, 2)}`).join(', ')
    const sk = r.skipped.length ? ` · ${r.skipped.length} rows skipped (${r.skipped.slice(0, 3).map((s) => `row ${s.row}: ${s.reason}`).join('; ')}${r.skipped.length > 3 ? '; …' : ''})` : ''
    const unk = r.unknown_staff_lines ? ` · ${r.unknown_staff_lines} lines with unknown staff` : ''
    const acc = r.accounts.length ? ` · ${r.accounts.join(', ')}` : ''
    return `Timelog uploaded: ${r.people} people · ${r.job_lines} job lines · ${fmt.num(r.days, 2)} days (${st}) · ${fmt.date(r.from)} to ${fmt.date(r.to)}${acc}${sk}${unk}`
  }
  const showMsg = (r) => toast(`${r.source === 'zoho_people' ? 'Zoho People' : 'Zoho Analytics'} (${r.mode}): ${r.rows} lines · ${r.created} new · ${r.updated} updated`)
  const byPerson = {}
  ;(rows || []).forEach((t) => { const k = t.staff_name; byPerson[k] = byPerson[k] || { staff_name: k, emp_code: t.emp_code, hours: 0, logged: 0, notApproved: 0, days: new Set(), jobs: new Set(), sows: new Set() }
    byPerson[k].hours += t.hours; byPerson[k].logged += t.days; if (t.approval_status !== 'Approved') byPerson[k].notApproved += t.days; byPerson[k].days.add(t.work_date); byPerson[k].jobs.add(t.job_code); if (t.sow_number) byPerson[k].sows.add(t.sow_number) })
  return (
    <>
      <div className="card" style={{ marginBottom: 16 }}>
        <div className="row">
          <input type="month" value={month} onChange={(e) => setMonth(e.target.value)} style={{ width: 170 }} />
          <button className="primary" disabled={busy} onClick={() => sync('zoho_people')}>Sync from Zoho People</button>
          <button disabled={busy} onClick={() => sync('zoho_analytics')}>Pull CTR from Zoho Analytics</button>
          <label className="btn">Upload timesheets (Excel or CSV)<input type="file" accept=".xlsx,.xlsm,.csv" hidden onChange={async (e) => {
            const f = e.target.files[0]; if (!f) return
            e.target.value = ''
            const r = await act(() => api.upload('/timesheets/upload-ctr', f)); if (!r) return
            toast(r.layout === 'days' ? timelogMsg(r) : `CTR uploaded: ${r.rows} lines · ${r.created} new · ${r.updated} updated · ${r.unknown_staff_lines} with unknown staff`); reload()
          }} /></label>
          <label className="btn">Upload leave<input type="file" accept=".xlsx,.xlsm,.csv" hidden onChange={(e) => uploadRef(e, '/leaves/upload', 'Leave')} /></label>
          <label className="btn">Upload holidays<input type="file" accept=".xlsx,.xlsm,.csv" hidden onChange={(e) => uploadRef(e, '/holidays/upload', 'Holidays')} /></label>
          <label className="row small" style={{ display: 'flex' }}><input type="checkbox" style={{ width: 'auto' }} checked={onlyUnmapped} onChange={(e) => setOnly(e.target.checked)} /> Unmapped lines only</label>
        </div>
        <p className="small muted" style={{ marginBottom: 0 }}>The CSV may be long (one row per person per day) or wide (one column per day of the month). Columns: Staff Name, Employee ID, Job Code, Project Description, Approving Manager, Date, Hours.<br />
          The Zoho Analytics timelog (Emp ID, Emp Name, Job Name, Status, one column per day, Total Divided Hours) is read in days; only Approved days are billed. Uploading a month again replaces that month's timelog lines.<br />
          Leave sheet: Employee ID (or Zoho ID or Email), Date (or From and To), Days, Leave Type. Holidays: Location, Date, Name. Uploading a file again updates it in place.</p>
      </div>
      <div className="card flush">
        <h2>{fmt.month(month)}: {rows?.length ?? 0} CTR lines, {Object.keys(byPerson).length} people</h2>
        <Table rows={Object.values(byPerson)} cols={[{ h: 'Staff', r: (p) => <>{p.staff_name}<div className="small muted">{p.emp_code}</div></> },
          { h: 'Dates logged', n: 1, r: (p) => p.days.size }, { h: 'Days', n: 1, r: (p) => fmt.num(p.logged, 2) },
          { h: 'Not approved', n: 1, r: (p) => p.notApproved ? <Badge s={fmt.num(p.notApproved, 2)} tone="amber" /> : '' }, { h: 'Hours', n: 1, r: (p) => fmt.num(p.hours) },
          { h: 'Job codes', r: (p) => <span className="mono">{[...p.jobs].join(', ')}</span> },
          { h: 'Mapped SOW', r: (p) => p.sows.size ? [...p.sows].join(', ') : <Badge s="Unmapped" tone="red" /> }]} />
      </div>
    </>
  )
}

function Roster() {
  const [rows, reload] = useLoad('/roster')
  const [accounts] = useLoad('/crm/accounts')
  const [emps, reloadEmps] = useLoad('/employees')
  const [sows] = useLoad('/sows')
  const [show, setShow] = useState(null)
  const act = useAction()
  return (
    <>
      <div className="row" style={{ justifyContent: 'space-between', marginBottom: 12 }}>
        <span className="muted">Who is deployed on which client, SOW and team. Replaces the client contact-list spreadsheet; update it on every on/off-boarding.</span>
        <div className="row"><button onClick={() => setShow('emp')}>New employee</button><button className="primary" onClick={() => setShow('new')}>Add to roster</button></div>
      </div>
      <div className="card flush">
        <Table rows={rows} cols={[{ h: 'Account', k: 'account' }, { h: 'Staff', r: (r) => <>{r.staff_name}<div className="small muted">{r.emp_code}</div></> },
          { h: 'SOW', k: 'sow_number' }, { h: 'Team', k: 'team' }, { h: 'Onboarded', r: (r) => fmt.date(r.onboard_date) },
          { h: 'Offboarded', r: (r) => r.offboard_date ? fmt.date(r.offboard_date) : <Badge s="Active" tone="green" /> },
          { h: '', r: (r) => <div className="row"><button className="sm" onClick={() => setShow(r)}>Edit</button>
            <button className="sm danger" onClick={async () => { await act(() => api.del(`/roster/${r.id}`), 'Removed'); reload() }}>Remove</button></div> }]} />
      </div>
      {show && show !== 'emp' && <FormModal title={show === 'new' ? 'Add to roster' : 'Edit roster entry'} initial={show === 'new' ? {} : { ...show, job_name: show.job_name || show.job_code, account_id: show.client_name ? show.account_id : null }} onClose={() => setShow(null)}
        fields={[{ k: 'account_id', label: 'Account', type: 'select', num: true, required: true, options: opts(accounts) },
          { k: 'employee_id', label: 'Employee', type: 'select', num: true, required: true, options: opts(emps, (e) => `${e.name} (${e.emp_code})`) },
          { k: 'sow_id', label: 'SOW', type: 'select', num: true, options: opts(sows, (s) => `${s.number} · ${s.account}`) }, { k: 'team', label: 'Team' },
          { k: 'onboard_date', label: 'Onboard date', type: 'date' }, { k: 'offboard_date', label: 'Offboard date', type: 'date' }]}
        onSubmit={async (v) => { await act(() => (show === 'new' ? api.post('/roster', v) : api.put(`/roster/${show.id}`, v)), 'Roster updated'); setShow(null); reload() }} />}
      {show === 'emp' && <FormModal title="New employee" onClose={() => setShow(null)} initial={{ location: 'India', cost_currency: 'GBP' }}
        fields={[{ k: 'emp_code', label: 'Employee ID (as in Zoho People)', required: true }, { k: 'name', label: 'Name', required: true },
          { k: 'email', label: 'Email' }, { k: 'designation', label: 'Designation' },
          { k: 'location', label: 'Location (holiday calendar)', type: 'select', options: ['India', 'UK', 'USA', 'UAE'].map((x) => ({ v: x, l: x })) },
          { k: 'cost_rate_day', label: 'Cost per day', type: 'number' }, { k: 'cost_currency', label: 'Cost currency', type: 'select', options: ['GBP', 'INR', 'USD', 'AED'].map((x) => ({ v: x, l: x })) }]}
        onSubmit={async (v) => { await act(() => api.post('/employees', v), 'Employee added'); setShow(null); reloadEmps() }} />}
    </>
  )
}

function JobCodes() {
  const [rows, reload] = useLoad('/job-codes')
  const [sows] = useLoad('/sows')
  const [accounts] = useLoad('/crm/accounts')
  const [unmapped, reloadUnmapped] = useLoad('/job-codes/unmapped')
  const [show, setShow] = useState(null)
  const [report, setReport] = useState(null)
  const { user } = useApp()
  const act = useAction()
  const canEdit = ['admin', 'pmo'].includes(user.role)
  const uploadMap = async (e) => {
    const f = e.target.files[0]; e.target.value = ''; if (!f) return
    const r = await act(() => api.upload('/job-codes/upload', f)); if (!r) return
    setReport(r); reload(); reloadUnmapped()
  }
  return (
    <>
      <div className="row" style={{ justifyContent: 'space-between', marginBottom: 12 }}>
        <span className="muted">Map each Zoho job to a SOW and client work item once. Every timesheet line is then tagged automatically.</span>
        {canEdit && <div className="row">
          <label className="btn">Upload job-code map<input type="file" accept=".xlsx,.xlsm,.csv" hidden onChange={uploadMap} /></label>
          <button className="primary" onClick={() => setShow('new')}>Add mapping</button>
        </div>}
      </div>
      <p className="small muted">Upload columns: Job, Project, Client, SOW, Work item code, Budget group, Description, WBS, CC, AUC, Day rate.
        Job codes match whatever the spaces or case. Fill Project and Client for generic jobs such as Development or HLD; the most specific row wins.
        Client names match the account name or a client name added under Admin → Client names.</p>
      {report && <div className="card">
        <div className="row" style={{ justifyContent: 'space-between' }}>
          <h2 style={{ margin: 0 }}>Upload: {report.rows} rows · {report.created} new · {report.updated} updated · {report.skipped.length} skipped · {report.mapped_lines} timesheet lines mapped{report.held_lines ? ` · ${report.held_lines} held (month signed off or invoiced)` : ''}</h2>
          <button className="sm" onClick={() => setReport(null)}>Close</button>
        </div>
        {report.skipped.length > 0 && <Table rows={report.skipped} cols={[{ h: 'Row', n: 1, k: 'row' }, { h: 'Reason', k: 'reason' }]} />}
      </div>}
      <div className="card flush">
        <Table rows={rows} cols={[{ h: 'Job', r: (j) => <span className="mono">{j.job_name || j.job_code}</span> }, { h: 'Project', r: (j) => j.project_name || 'Any' },
          { h: 'Client', r: (j) => j.client_name ? <>{j.client_name}{j.client_name !== j.account && <div className="small muted">{j.account}</div>}</> : 'Any' },
          { h: 'SOW', k: 'sow_number' }, { h: 'Team', k: 'team' },
          { h: 'Client work item', r: (j) => j.client_code ? <><span className="mono">{j.client_code}</span><div className="small muted">{j.budget_group}</div></> : '—' },
          { h: 'Rate', n: 1, r: (j) => (j.bill_rate_day ? fmt.num(j.bill_rate_day, 2) : '—') },
          ...(canEdit ? [{ h: '', r: (j) => <div className="row"><button className="sm" onClick={() => setShow(j)}>Edit</button>
            <button className="sm danger" onClick={async () => { await act(() => api.del(`/job-codes/${j.id}`), 'Removed'); reload() }}>Remove</button></div> }] : [])]} />
      </div>
      <div className="card flush">
        <h2 style={{ padding: '14px 18px 0' }}>Unmapped timesheet lines ({unmapped?.length ?? 0})</h2>
        <Table rows={unmapped} empty="Every timesheet line maps to a SOW" cols={[{ h: 'Person', r: (u) => <>{u.staff_name}<div className="small muted">{u.emp_code}</div></> },
          { h: 'Job', r: (u) => <span className="mono">{u.job_code}</span> }, { h: 'Project', r: (u) => u.project_description || '—' }, { h: 'Client', r: (u) => u.client_name || '—' },
          { h: 'Dates', r: (u) => `${fmt.date(u.from)} to ${fmt.date(u.to)}` }, { h: 'Days', n: 1, r: (u) => fmt.num(u.days, 2) },
          { h: 'Why', r: (u) => <span className="small">{u.reason}</span> }]} />
      </div>
      {show && <FormModal title="Job code mapping" wide initial={show === 'new' ? {} : { ...show, job_name: show.job_name || show.job_code, account_id: show.client_name ? show.account_id : null }} onClose={() => setShow(null)}
        fields={[{ k: 'job_name', label: 'Job (as in Zoho People)', required: true },
          { k: 'sow_id', label: 'SOW', type: 'select', num: true, required: true, options: opts(sows, (s) => `${s.number} · ${s.title}`) }, { k: 'team', label: 'Team' },
          { k: 'project_name', label: 'Project (only for generic jobs)', help: 'Empty = any project' },
          { k: 'account_id', label: 'Client (only for generic jobs)', type: 'select', num: true, options: opts(accounts), help: 'Empty = any client' },
          { k: 'client_code', label: 'Client project code / defect / PBI', placeholder: 'e.g. STLVF-2003', help: 'Shown in the client timesheet pack' },
          { k: 'budget_group', label: 'Budget group', placeholder: 'e.g. Test Management' }, { k: 'description', label: 'Description' },
          { k: 'comments', label: 'Additional comments' }, { k: 'client_lead', label: 'Client PM / lead' },
          { k: 'bill_rate_day', label: 'Day rate for this work item', type: 'number', help: 'Empty = the person’s forecast rate' },
          { k: 'wbs', label: 'WBS' }, { k: 'cost_centre', label: 'Cost centre (CC)' }, { k: 'auc', label: 'AUC' }, { k: 'item_status', label: 'Status' }]}
        onSubmit={async (v) => { await act(() => (show === 'new' ? api.post('/job-codes', v) : api.put(`/job-codes/${show.id}`, v)), 'Saved'); setShow(null); reload(); reloadUnmapped() }} />}
    </>
  )
}

function HolidaysLeave() {
  const [hols, reloadH] = useLoad('/holidays')
  const [leaves, reloadL] = useLoad('/leaves')
  const [emps] = useLoad('/employees')
  const [show, setShow] = useState(null)
  const act = useAction()
  const name = (id) => emps?.find((e) => e.id === id)?.name
  return (
    <div className="grid g2">
      <div className="card flush">
        <div className="row" style={{ justifyContent: 'space-between', padding: '14px 18px' }}><h2 style={{ margin: 0 }}>Public holidays</h2><button onClick={() => setShow('hol')}>Add</button></div>
        <Table rows={hols} cols={[{ h: 'Date', r: (h) => fmt.date(h.day) }, { h: 'Location', k: 'location' }, { h: 'Holiday', k: 'name' },
          { h: '', r: (h) => <button className="sm danger" onClick={async () => { await act(() => api.del(`/holidays/${h.id}`)); reloadH() }}>×</button> }]} />
      </div>
      <div className="card flush">
        <div className="row" style={{ justifyContent: 'space-between', padding: '14px 18px' }}><h2 style={{ margin: 0 }}>Leave</h2><button onClick={() => setShow('leave')}>Add</button></div>
        <Table rows={leaves} cols={[{ h: 'Date', r: (l) => fmt.date(l.day) }, { h: 'Staff', r: (l) => name(l.employee_id) }, { h: 'Days', n: 1, k: 'days' }, { h: 'Type', k: 'leave_type' },
          { h: '', r: (l) => <button className="sm danger" onClick={async () => { await act(() => api.del(`/leaves/${l.id}`)); reloadL() }}>×</button> }]} />
      </div>
      {show === 'hol' && <FormModal title="Add public holiday" onClose={() => setShow(null)} initial={{ location: 'India' }}
        fields={[{ k: 'day', label: 'Date', type: 'date', required: true }, { k: 'location', label: 'Location', type: 'select', options: ['India', 'UK', 'USA', 'UAE'].map((x) => ({ v: x, l: x })) }, { k: 'name', label: 'Name', required: true, full: true }]}
        onSubmit={async (v) => { await act(() => api.post('/holidays', v), 'Added'); setShow(null); reloadH() }} />}
      {show === 'leave' && <FormModal title="Add leave" onClose={() => setShow(null)} initial={{ days: 1, leave_type: 'Annual' }}
        fields={[{ k: 'employee_id', label: 'Employee', type: 'select', num: true, required: true, options: opts(emps) }, { k: 'day', label: 'Date', type: 'date', required: true },
          { k: 'days', label: 'Days (0.5 for half day)', type: 'number' }, { k: 'leave_type', label: 'Type', type: 'select', options: ['Annual', 'Sick', 'Casual', 'Comp-off'].map((x) => ({ v: x, l: x })) }]}
        onSubmit={async (v) => { await act(() => api.post('/leaves', v), 'Added'); setShow(null); reloadL() }} />}
    </div>
  )
}
