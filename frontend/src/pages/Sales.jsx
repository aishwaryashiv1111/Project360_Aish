import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, fmt } from '../api'
import { CallButton, FollowUpCard, FollowUpForm, RecordingPlayer, WhatsAppButton, WhatsAppThread, dur, fromUtc } from '../components/Comms'
import { Badge, Table, Tabs, useApp, useLoad } from '../components/ui'

// ================================================================ My day (mobile-first)
export function MyDay() {
  const { user, cfg } = useApp()
  const fuOn = !!cfg.features?.follow_ups
  const convOn = !!cfg.features?.conversations
  const [d, reload] = useLoad('/my-day')
  const [add, setAdd] = useState(false)
  useEffect(() => { const t = setInterval(reload, 60000); return () => clearInterval(t) }, [reload])
  if (!d) return <div className="empty">Loading…</div>
  const groups = ['Overdue', 'Today', 'Upcoming'].map((b) => [b, d.follow_ups.filter((f) => f.bucket === b)])
  const hour = new Date().getHours()
  return (
    <div className="myday">
      <div className="page-head">
        <div><h1>{hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening'}, {user.name.split(' ')[0]}</h1>
          {fuOn ? <p>{d.follow_ups.filter((f) => f.bucket !== 'Upcoming').length} follow-ups to do today · {d.follow_ups.filter((f) => f.bucket === 'Overdue').length} overdue</p>
            : <p>{convOn ? 'Your calls, WhatsApp and standing this month.' : 'Your standing this month.'} Tasks and follow-ups are in Zoho CRM.</p>}</div>
        {fuOn && <button className="primary" onClick={() => setAdd(true)}>+ Follow-up</button>}
      </div>
      {d.me && (
        <Link to="/leaderboard" className="me-strip">
          <div><span>Rank</span><b>#{d.me.rank}<small> of {d.team_size}</small></b></div>
          <div><span>Points</span><b>{d.me.activity_points}</b></div>
          {convOn && <div><span>Calls</span><b>{d.me.calls}</b></div>}
          {convOn && <div><span>WhatsApp</span><b>{d.me.whatsapp}</b></div>}
          <div><span>Won</span><b>{fmt.money(d.me.revenue_won)}</b></div>
        </Link>
      )}
      {convOn && !d.my_phone && d.modes.telephony === 'live' && <div className="alert">Add your phone number (click your name, top right) so the dialer can ring you first.</div>}
      {groups.map(([b, list]) => list.length > 0 && (
        <section key={b} style={{ marginBottom: 18 }}>
          <h3 className={`bucket-h ${b.toLowerCase()}`}>{b} <span>{list.length}</span></h3>
          <div className="fu-grid">{list.map((f) => <FollowUpCard key={f.id} f={f} onChange={reload} compact />)}</div>
        </section>
      ))}
      {fuOn && d.follow_ups.length === 0 && <div className="card empty">Nothing due. Add a follow-up, or set cadence rules in Admin → Follow-up rules.</div>}
      {convOn && <><h3 style={{ marginTop: 8 }}>My recent calls and messages</h3>
      <div className="card flush"><CommsTable rows={d.recent} /></div></>}
      {fuOn && add && <FollowUpForm onClose={() => setAdd(false)} onSaved={reload} />}
    </div>
  )
}

export function CommsTable({ rows }) {
  return (
    <Table rows={rows} empty="No calls or messages yet" cols={[
      { h: 'When', r: (c) => fromUtc(c.created_at).toLocaleString('en-GB', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }) },
      { h: '', r: (c) => c.channel === 'call' ? '📞' : '💬' },
      { h: 'With', r: (c) => <>{c.contact || c.to_number || c.from_number}<div className="small muted">{c.account}</div></> },
      { h: 'Detail', r: (c) => c.channel === 'call' ? <>{c.status} · {dur(c.duration_sec)}{c.outcome && <div className="small muted">{c.outcome}</div>}</>
        : <span className="small">{c.direction === 'inbound' ? '← ' : '→ '}{(c.body || '').slice(0, 80)}</span> },
      { h: 'By', k: 'user' },
      { h: '', r: (c) => c.has_recording ? <RecordingPlayer id={c.id} /> : null },
    ]} />
  )
}

// ================================================================ Leaderboard (live)
const MEDAL = ['🥇', '🥈', '🥉']

export function Leaderboard() {
  const [period, setPeriod] = useState('month')
  const [d, reload] = useLoad(`/leaderboard?period=${period}`)
  const { user, cfg } = useApp()
  const fuOn = !!cfg.features?.follow_ups
  const convOn = !!cfg.features?.conversations
  useEffect(() => { const t = setInterval(reload, 30000); return () => clearInterval(t) }, [reload])
  if (!d) return <div className="empty">Loading…</div>
  const board = (rows, metric, fmtv, sub) => (
    <div className="card lb">
      {rows.map((r) => (
        <div key={r.user_id} className={`lb-row ${r.user_id === user.id ? 'me' : ''}`}>
          <span className="lb-rank">{MEDAL[r.rank - 1] || r.rank}</span>
          <span className="lb-name"><b>{r.name}</b><small>{sub(r)}</small></span>
          <span className="lb-val">{fmtv(r[metric])}</span>
          <span className="lb-bar"><i style={{ width: `${rows[0][metric] ? (100 * r[metric]) / rows[0][metric] : 0}%` }} /></span>
        </div>
      ))}
      {rows.length === 0 && <div className="empty">No sales users yet.</div>}
    </div>
  )
  return (
    <>
      <div className="page-head">
        <div><h1>Leaderboard</h1><p>Updates every 30 seconds · since {fmt.date(d.from)} · last update {new Date().toLocaleTimeString('en-GB')}</p></div>
        <div className="row">{['week', 'month', 'quarter', 'year'].map((p) => <button key={p} className={`sm ${period === p ? 'primary' : ''}`} onClick={() => setPeriod(p)}>This {p}</button>)}</div>
      </div>
      <div className="grid g2">
        <div><h2>Revenue won</h2>{board(d.revenue, 'revenue_won', (v) => fmt.money(v), (r) => `${r.deals_won} deal${r.deals_won === 1 ? '' : 's'} closed-won`)}</div>
        <div><h2>Activity</h2>{board(d.activity, 'activity_points', (v) => `${v} pts`, (r) => (convOn ? `${r.calls} calls · ${r.whatsapp} WhatsApp · ` : '') + `${r.meetings} meetings` + (fuOn ? ` · ${r.follow_ups_done} follow-ups` : ''))}</div>
      </div>
      <div className="card flush" style={{ marginTop: 16 }}>
        <h2>Detail</h2>
        <Table rows={d.activity} cols={[{ h: 'Name', k: 'name' }, { h: 'Won', n: 1, r: (r) => fmt.money(r.revenue_won) }, ...(convOn ? [{ h: 'Calls', n: 1, k: 'calls' },
          { h: 'Talk time', n: 1, r: (r) => `${Math.round(r.call_minutes)} min` }, { h: 'WhatsApp', n: 1, k: 'whatsapp' }] : []), { h: 'Meetings', n: 1, k: 'meetings' },
          ...(fuOn ? [{ h: 'Follow-ups done', n: 1, k: 'follow_ups_done' }, { h: 'Overdue now', n: 1, r: (r) => <span className={r.overdue ? 'badge red' : ''}>{r.overdue}</span> }] : []),
          { h: 'Points', n: 1, r: (r) => <b>{r.activity_points}</b> }]} />
        <p className="small muted" style={{ padding: '0 18px' }}>Points: {convOn && <>connected call {d.points.calls} · WhatsApp sent {d.points.whatsapp} · </>}meeting logged {d.points.meetings}{fuOn && <> · follow-up done {d.points.follow_ups_done}</>}.</p>
      </div>
    </>
  )
}

// ================================================================ Conversations: WhatsApp inbox + call log
export function Conversations() {
  const [tab, setTab] = useState('WhatsApp')
  const [threads, reload] = useLoad('/whatsapp/threads')
  const [calls, reloadCalls] = useLoad('/communications?channel=call&limit=200')
  const [sel, setSel] = useState(null)
  useEffect(() => { const t = setInterval(reload, 20000); return () => clearInterval(t) }, [reload])
  useEffect(() => { if (!sel && threads?.length) setSel(threads.find((t) => t.contact_id)?.contact_id) }, [threads, sel])
  return (
    <>
      <div className="page-head"><div><h1>Conversations</h1><p>Every WhatsApp message and call, synced to the contact and deal automatically.</p></div></div>
      <Tabs tabs={['WhatsApp', 'Calls']} on={tab} set={setTab} />
      {tab === 'WhatsApp' && (
        <div className="grid inbox">
          <div className="card flush thread-list">
            {(threads || []).map((t) => (
              <div key={t.key} className={`thread ${sel === t.contact_id ? 'on' : ''}`} onClick={() => t.contact_id && setSel(t.contact_id)}>
                <div className="row" style={{ justifyContent: 'space-between' }}><b>{t.contact}</b>
                  <span className="small muted">{fromUtc(t.last_at).toLocaleDateString('en-GB', { day: '2-digit', month: 'short' })}</span></div>
                <div className="small muted">{t.account}</div>
                <div className="small">{t.last_direction === 'inbound' ? '' : 'You: '}{(t.last_text || '').slice(0, 60)}</div>
                {t.awaiting_reply && <Badge s="Awaiting reply" tone="amber" />}
                {!t.contact_id && <Badge s="Unknown number: add as contact" tone="red" />}
              </div>
            ))}
            {threads?.length === 0 && <div className="empty">No WhatsApp conversations yet.</div>}
          </div>
          <div className="card">{sel ? <WhatsAppThread key={sel} contactId={sel} onChange={reload} /> : <div className="empty">Pick a conversation.</div>}</div>
        </div>
      )}
      {tab === 'Calls' && <div className="card flush"><CommsTable rows={calls} /><div style={{ padding: 12 }}><button className="sm" onClick={reloadCalls}>Refresh</button></div></div>}
    </>
  )
}

// ================================================================ Follow-ups (mine / team)
export function FollowUps() {
  const { user } = useApp()
  const [scope, setScope] = useState(user.role === 'sales' ? 'mine' : 'team')
  const [status, setStatus] = useState('Open')
  const [rows, reload] = useLoad(`/follow-ups?scope=${scope}&status=${status}`)
  const [add, setAdd] = useState(false)
  return (
    <>
      <div className="page-head">
        <div><h1>Follow-ups</h1><p>One-off, recurring (custom cadence), from call outcomes, or created by stage rules (Admin → Follow-up rules).</p></div>
        <button className="primary" onClick={() => setAdd(true)}>+ Follow-up</button>
      </div>
      <div className="row" style={{ marginBottom: 12 }}>
        {['mine', 'team'].map((s) => <button key={s} className={`sm ${scope === s ? 'primary' : ''}`} onClick={() => setScope(s)}>{s === 'mine' ? 'Mine' : 'Whole team'}</button>)}
        <span style={{ width: 12 }} />
        {['Open', 'Done', 'Skipped', 'all'].map((s) => <button key={s} className={`sm ${status === s ? 'primary' : ''}`} onClick={() => setStatus(s)}>{s === 'all' ? 'All' : s}</button>)}
      </div>
      {status === 'Open' ? (
        <div className="fu-grid">{(rows || []).map((f) => <FollowUpCard key={f.id} f={f} onChange={reload} />)}
          {rows?.length === 0 && <div className="card empty">Nothing open.</div>}</div>
      ) : (
        <div className="card flush"><Table rows={rows} cols={[{ h: 'Due', r: (f) => fromUtc(f.due_at).toLocaleString('en-GB') }, { h: 'Follow-up', k: 'title' },
          { h: 'Owner', k: 'owner' }, { h: 'Channel', k: 'channel' }, { h: 'Status', r: (f) => <Badge s={f.status} /> }, { h: 'Outcome', k: 'outcome' }, { h: 'Source', k: 'source' }]} /></div>
      )}
      {add && <FollowUpForm onClose={() => setAdd(false)} onSaved={reload} />}
    </>
  )
}

export { CallButton, WhatsAppButton }
