import { useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api, fmt } from '../api'
import { Badge, CURRENCIES, FormModal, Table, Tabs, opts, useAction, useApp, useLoad } from '../components/ui'
import AccountPicker from '../components/AccountPicker'
import { CallButton, FollowUpCard, FollowUpForm, WhatsAppButton } from '../components/Comms'
import { CommsTable } from './Sales'

const ENTITY_CURRENCY = { UK: 'GBP', US: 'USD', IN: 'INR', AE: 'AED' }

const STAGES = ['Qualification', 'Needs Analysis', 'Proposal', 'Negotiation', 'Closed-Won', 'Closed-Lost']

function dealFields(accounts, users, edit, reloadAccounts, serviceLines = []) {
  return [
    { k: 'name', label: 'Deal name', required: true, full: true },
    { k: 'account_id', label: 'Account', required: true, full: true, type: 'custom', help: 'Search existing clients; a new client can be created here',
      render: ({ value, onChange, values, set }) => (
        <AccountPicker value={value} accounts={accounts} users={users} required onCreated={reloadAccounts}
          onChange={(id, a) => {
            onChange(id)
            if (a && !values.account_head_id && a.account_head_id) set('account_head_id', a.account_head_id)
            if (a && !values._currency_touched && ENTITY_CURRENCY[a.entity_code]) set('currency', ENTITY_CURRENCY[a.entity_code])
          }} />) },
    { k: 'deal_type', label: 'Type', type: 'select', options: [{ v: 'New', l: 'New' }, { v: 'Extension', l: 'Extension' }] },
    { k: 'service_line', label: 'Service line', type: 'select', options: serviceLines.map((x) => ({ v: x, l: x })) },
    { k: 'amount', label: 'Value', type: 'number', required: true },
    { k: 'currency', label: 'Currency', type: 'custom', render: ({ value, onChange, set }) => (
      <select value={value || ''} onChange={(e) => { onChange(e.target.value); set('_currency_touched', true) }}>
        {CURRENCIES.map((c) => <option key={c.v} value={c.v}>{c.l}</option>)}</select>) },
    { k: 'expected_close', label: 'Expected close', type: 'date' },
    !edit && { k: 'stage', label: 'Stage', type: 'select', options: STAGES.slice(0, 4).map((s) => ({ v: s, l: s })) },
    { k: 'account_head_id', label: 'Account Head', type: 'select', num: true, options: opts(users), help: 'Defaults to the account’s head' },
    { k: 'client_requester', label: 'Client requester', placeholder: 'Client contact raising the SOW' },
    { k: 'description', label: 'Description', type: 'textarea', full: true },
  ].filter(Boolean)
}

export function Deals() {
  const [params] = useSearchParams()
  const [rows, reload] = useLoad('/crm/deals')
  const [accounts, reloadAccounts] = useLoad('/crm/accounts')
  const [users] = useLoad('/users')
  const [view, setView] = useState('Board')
  const [show, setShow] = useState(params.get('new') ? 'new' : null)
  const act = useAction()
  const nav = useNavigate()
  const { cfg, user } = useApp()
  const zohoCrm = cfg.crm_source === 'zoho_crm'
  const sync = async () => {
    const r = await act(() => api.post('/integrations/zoho-crm/sync'))
    act(async () => r, `Zoho CRM (${r.mode}): ${r.deals} deals checked, ${r.handed_to_pmo} new Closed-Won handed to PMO${r.needs_attention.length ? `, ${r.needs_attention.length} need attention` : ''}`)
    reload()
  }
  const move = async (d, stage) => { await act(() => api.post(`/crm/deals/${d.id}/stage`, { stage }), stage === 'Closed-Won' ? 'Closed-Won: PMO intake and project created' : `Moved to ${stage}`); reload() }
  return (
    <>
      <div className="page-head">
        <div><h1>Deals</h1><p>{zohoCrm ? <>Deals are managed in <b>Zoho CRM</b>. Closed-Won deals sync in and go straight to the PMO inbox.</>
          : <>Moving a deal to <b>Closed-Won</b> automatically raises a PMO intake and creates the project.</>}</p></div>
        <div className="row">
          <button onClick={sync}>Sync from Zoho CRM</button>
          {!zohoCrm && <button className="primary" onClick={() => setShow('new')}>New deal</button>}
        </div>
      </div>
      <Tabs tabs={['Board', 'List']} on={view} set={setView} />
      {view === 'Board' ? (
        <div className="kanban">
          {STAGES.map((s) => {
            const ds = (rows || []).filter((d) => d.stage === s)
            const total = ds.reduce((a, d) => a + d.amount, 0)
            return (
              <div className="col" key={s}>
                <h3><span>{s}</span><span className="muted">{ds.length}</span></h3>
                {ds.map((d) => (
                  <div className="dcard" key={d.id} onClick={() => nav(`/deals/${d.id}`)}>
                    <div className="t">{d.name}</div>
                    <div className="s">{d.account_name}</div>
                    <div className="row" style={{ justifyContent: 'space-between', marginTop: 6 }}>
                      <b>{fmt.money(d.amount, d.currency)}</b>
                      {d.intake_status && <Badge s={`PMO: ${d.intake_status}`} tone={d.intake_status === 'New' ? 'amber' : 'green'} />}
                    </div>
                    {!s.startsWith('Closed') && !zohoCrm && d.crm_source !== 'zoho_crm' && (
                      <select className="small" style={{ marginTop: 8 }} value="" onClick={(e) => e.stopPropagation()} onChange={(e) => e.target.value && move(d, e.target.value)}>
                        <option value="">Move to…</option>{STAGES.filter((x) => x !== s).map((x) => <option key={x}>{x}</option>)}
                      </select>
                    )}
                  </div>
                ))}
                {ds.length > 0 && <div className="muted small">Total {fmt.num(total, 0)}</div>}
              </div>
            )
          })}
        </div>
      ) : (
        <div className="card flush">
          <Table rows={rows} onRow={(d) => nav(`/deals/${d.id}`)} cols={[
            { h: 'Deal', r: (d) => <b>{d.name}</b> }, { h: 'Account', k: 'account_name' }, { h: 'Stage', r: (d) => <Badge s={d.stage} /> },
            { h: 'Type', k: 'deal_type' }, { h: 'Prob.', n: 1, r: (d) => `${d.probability}%` }, { h: 'Close', r: (d) => fmt.date(d.expected_close) },
            { h: 'Value', n: 1, r: (d) => fmt.money(d.amount, d.currency) }, { h: 'PMO', r: (d) => d.intake_status ? <Badge s={d.intake_status} /> : '' },
          ]} />
        </div>
      )}
      {show === 'new' && <FormModal title="New deal" fields={dealFields(accounts, users, false, reloadAccounts, cfg.service_lines)} onClose={() => setShow(null)}
        initial={{ currency: 'GBP', deal_type: 'New', stage: 'Qualification', account_id: params.get('new') ? Number(params.get('new')) : undefined }}
        onSubmit={async ({ _currency_touched, ...v }) => { if (!v.account_id) throw new Error('Choose or create an account'); const d = await act(() => api.post('/crm/deals', v), 'Deal created'); setShow(null); nav(`/deals/${d.id}`) }} />}
    </>
  )
}

export function DealDetail() {
  const { id } = useParams()
  const [d, reload] = useLoad(`/crm/deals/${id}`)
  const [accounts, reloadAccounts] = useLoad('/crm/accounts')
  const [users] = useLoad('/users')
  const [edit, setEdit] = useState(false)
  const [note, setNote] = useState('')
  const [kind, setKind] = useState('Note')
  const [fu, setFu] = useState(false)
  const [contacts] = useLoad(d ? `/crm/accounts/${d.account_id}` : null)
  const { cfg } = useApp()
  const fuOn = !!cfg.features?.follow_ups
  const [fus, reloadFus] = useLoad(fuOn ? `/follow-ups?deal_id=${id}&status=Open` : null)
  const convOn = !!cfg.features?.conversations
  const [comms, reloadComms] = useLoad(convOn ? `/communications?deal_id=${id}` : null)
  const act = useAction()
  if (!d) return <div className="empty">Loading…</div>
  const readOnly = cfg.crm_source === 'zoho_crm' || d.crm_source === 'zoho_crm'
  const closed = d.stage.startsWith('Closed') || readOnly
  return (
    <>
      <div className="page-head">
        <div><p><Link to="/deals">Deals</Link> / <Link to={`/accounts/${d.account_id}`}>{d.account_name}</Link></p><h1>{d.name}</h1></div>
        <div className="row">
          {readOnly ? (d.zoho_url ? <a href={d.zoho_url} target="_blank" rel="noreferrer" className="btn">Open in Zoho CRM</a> : null)
            : <button onClick={() => setEdit(true)}>Edit</button>}
          {d.project_id && <Link to={`/projects/${d.project_id}`}><button className="primary">Open project</button></Link>}
        </div>
      </div>
      <div className="card" style={{ marginBottom: 16 }}>
        {readOnly ? <div className="row" style={{ marginBottom: 12 }}><span className="muted small">Stage</span><Badge s={d.stage} /></div> : <div className="flow">
          {STAGES.map((s) => (
            <button key={s} className={`sm ${d.stage === s ? 'primary' : ''}`} disabled={closed || d.stage === s}
              onClick={async () => { await act(() => api.post(`/crm/deals/${id}/stage`, { stage: s }), s === 'Closed-Won' ? 'Closed-Won: handed to PMO' : `Moved to ${s}`); reload() }}>{s}</button>
          ))}
        </div>}
        {readOnly && <div className="alert info">Read-only: this deal is managed in Zoho CRM and syncs in every 15 minutes. Change it in Zoho CRM.</div>}
        {d.crm_sync_error && <div className="alert">Not handed to PMO: {d.crm_sync_error}</div>}
        <div className="meta">
          <div><span>Value</span><b>{fmt.money(d.amount, d.currency)}</b></div><div><span>Probability</span><b>{d.probability}%</b></div>
          <div><span>Service line</span><b>{d.service_line || '—'}</b></div>
          <div><span>Type</span><b>{d.deal_type}</b></div><div><span>Expected close</span><b>{fmt.date(d.expected_close)}</b></div>
          <div><span>Account Head</span><b>{users?.find((u) => u.id === d.account_head_id)?.name || '—'}</b></div>
          <div><span>Client requester</span><b>{d.client_requester || '—'}</b></div>
          <div><span>PMO intake</span><b>{d.intake_status ? <Badge s={d.intake_status} /> : '—'}</b></div>
        </div>
        {d.description && <p className="muted">{d.description}</p>}
      </div>
      <div className={`grid ${fuOn ? 'g2' : ''}`} style={{ marginBottom: 16, alignItems: 'start' }}>
        <div className="card flush">
          <h2>Contacts</h2>
          <Table rows={contacts?.contacts} empty="No contacts on this account. Add them on the account page." cols={[
            { h: 'Contact', r: (c) => <>{c.name}<div className="small muted">{c.title} · {c.phone || 'no phone'}</div></> },
            ...(convOn ? [{ h: '', r: (c) => <div className="row" style={{ justifyContent: 'flex-end' }}>
              <CallButton contact={c} dealId={d.id} small onDone={() => { reload(); reloadComms() }} />
              <WhatsAppButton contact={c} dealId={d.id} small onDone={() => { reload(); reloadComms() }} /></div> }] : [])]} />
        </div>
        {fuOn && <div className="card">
          <div className="row" style={{ justifyContent: 'space-between', marginBottom: 10 }}><h2 style={{ margin: 0 }}>Follow-ups</h2>
            <button className="sm primary" onClick={() => setFu(true)}>+ Follow-up</button></div>
          <div style={{ display: 'grid', gap: 8 }}>{(fus || []).map((f) => <FollowUpCard key={f.id} f={f} onChange={reloadFus} compact />)}</div>
          {fus?.length === 0 && <div className="muted small">No open follow-ups for this deal.</div>}
        </div>}
      </div>
      <div className="card" style={{ marginBottom: 16 }}>
        <h2>Activity</h2>
        {readOnly && <p className="muted small">Meetings, notes and tasks are logged in Zoho CRM.</p>}
        {!readOnly && <div className="row" style={{ marginBottom: 12 }}>
          <select value={kind} onChange={(e) => setKind(e.target.value)} style={{ width: 130 }}>{['Note', 'Meeting', 'Call', 'Email'].map((k) => <option key={k}>{k}</option>)}</select>
          <input placeholder="Log a meeting, call, email or note…" value={note} onChange={(e) => setNote(e.target.value)} style={{ flex: 1 }} />
          <button className="primary" disabled={!note} onClick={async () => { await act(() => api.post(`/crm/deals/${id}/activities`, { note, kind })); setNote(''); reload() }}>Add</button>
        </div>}
        <Table rows={d.activities} cols={[{ h: 'When', r: (a) => fmt.date(a.created_at) }, { h: 'Type', r: (a) => <Badge s={a.kind} /> }, { h: 'Note', k: 'note' }, { h: 'By', r: (a) => a.user || 'System' }]} />
      </div>
      {convOn && <div className="card flush"><h2>Calls and WhatsApp</h2><CommsTable rows={comms} /></div>}
      {fuOn && fu && <FollowUpForm initial={{ deal_id: d.id, account_id: d.account_id, title: `Follow up: ${d.name}` }} contacts={contacts?.contacts}
        onClose={() => setFu(false)} onSaved={reloadFus} />}
      {edit && !readOnly && <FormModal title="Edit deal" fields={dealFields(accounts, users, true, reloadAccounts, cfg.service_lines)} initial={d} onClose={() => setEdit(false)}
        onSubmit={async ({ _currency_touched, ...v }) => { await act(() => api.put(`/crm/deals/${id}`, v), 'Saved'); setEdit(false); reload() }} />}
    </>
  )
}
