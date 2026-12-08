import { useEffect, useRef, useState } from 'react'
import { api, auth, fmt } from '../api'
import { Badge, FormModal, Modal, useAction, useApp, useLoad } from './ui'

const OUTCOMES = ['Interested', 'Call back later', 'Sent details', 'Not reachable', 'Wrong contact', 'Not interested']
export const CHANNELS = ['Call', 'WhatsApp', 'Meeting', 'Email', 'Task']

export const dur = (s) => `${Math.floor((s || 0) / 60)}m ${String((s || 0) % 60).padStart(2, '0')}s`
const atTime = (days, hour = 10) => { const d = new Date(); d.setDate(d.getDate() + days); d.setHours(hour, 0, 0, 0); return d }
export const localInput = (d) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16)
// the API stores UTC; datetime-local is local time
export const toUtc = (local) => new Date(local).toISOString().slice(0, 19)
export const fromUtc = (iso) => new Date(iso.endsWith('Z') ? iso : `${iso}Z`)

// ---------------------------------------------------------------- 1-click call
export function CallButton({ contact, dealId, small, onDone, label = 'Call' }) {
  const [call, setCall] = useState(null)
  const [busy, setBusy] = useState(false)
  const act = useAction()
  const { cfg } = useApp()
  if (!cfg.features?.conversations) return null  // calls and WhatsApp are switched off for every role
  if (!contact?.phone) return <button className={small ? 'sm' : ''} disabled title="No phone number on this contact">📞 {label}</button>
  const start = async () => {
    setBusy(true)
    try { setCall(await act(() => api.post('/calls', { contact_id: contact.id, deal_id: dealId }))) } finally { setBusy(false) }
  }
  return (
    <>
      <button className={`${small ? 'sm' : ''} call-btn`} disabled={busy} onClick={start} title={`Call ${contact.phone}`}>📞 {busy ? 'Calling…' : label}</button>
      {call && <CallPanel call={call} contact={contact} onClose={() => { setCall(null); onDone?.() }} />}
    </>
  )
}

function CallPanel({ call: initial, contact, onClose }) {
  const [call, setCall] = useState(initial)
  const [outcome, setOutcome] = useState('')
  const [notes, setNotes] = useState('')
  const [next, setNext] = useState(null)
  const act = useAction()
  const { cfg } = useApp()
  const fuOn = !!cfg?.features?.follow_ups
  const live = call.provider === 'exotel'
  const final = ['completed', 'no-answer', 'busy', 'failed', 'canceled'].includes(call.status)
  useEffect(() => { // live calls: poll until Exotel reports the end of the call
    if (!live || final) return
    const t = setInterval(() => api.post(`/calls/${call.id}/refresh`).then(setCall).catch(() => {}), 5000)
    return () => clearInterval(t)
  }, [live, final, call.id])
  const save = async () => {
    await act(() => api.post(`/calls/${call.id}/outcome`, { outcome, notes, follow_up: next ? { due_at: toUtc(next.at), channel: next.channel, title: next.title } : null }),
      next ? 'Call logged and follow-up scheduled' : 'Call logged')
    onClose()
  }
  return (
    <Modal title={`Call · ${contact.name}`} onClose={onClose}>
      {!final ? (
        <div className="alert info">{live ? <>Exotel is ringing <b>your phone</b> first. Answer it and you'll be connected to {contact.phone}.</> : 'Connecting…'}</div>
      ) : (
        <div className="meta" style={{ marginBottom: 12 }}>
          <div><span>Status</span><b><Badge s={call.status} tone={call.status === 'completed' ? 'green' : 'amber'} /></b></div>
          <div><span>Duration</span><b>{dur(call.duration_sec)}</b></div>
          <div><span>Number</span><b>{call.to_number}</b></div>
          <div><span>Recording</span><b>{call.has_recording ? 'Saved' : call.recorded ? 'Processing' : 'Off for this contact'}</b></div>
        </div>
      )}
      {call.provider === 'mock' && <p className="small muted">Simulated call (telephony in mock mode). Connect Exotel in Integrations to place real calls.</p>}
      {call.has_recording && <RecordingPlayer id={call.id} />}
      <h3 style={{ marginTop: 12 }}>How did it go?</h3>
      <div className="chips" style={{ marginBottom: 10 }}>{OUTCOMES.map((o) => <button key={o} type="button" className={`chip ${outcome === o ? 'on' : ''}`} onClick={() => setOutcome(o)}>{o}</button>)}</div>
      <textarea placeholder="Notes (optional)" value={notes} onChange={(e) => setNotes(e.target.value)} style={{ minHeight: 60 }} />
      {fuOn && <><h3 style={{ marginTop: 12 }}>Next follow-up</h3>
      <div className="chips">
        {[['Tomorrow 10:00', 1, 10], ['In 3 days', 3, 10], ['Next week', 7, 10]].map(([l, d, h]) => (
          <button key={l} type="button" className={`chip ${next?.label === l ? 'on' : ''}`}
            onClick={() => setNext({ label: l, at: localInput(atTime(d, h)), channel: 'Call', title: `Follow up with ${contact.name}` })}>{l}</button>))}
        <button type="button" className={`chip ${!next ? 'on' : ''}`} onClick={() => setNext(null)}>No follow-up</button>
      </div>
      {next && <div className="form" style={{ marginTop: 10 }}>
        <label className="f">When<input type="datetime-local" value={next.at} onChange={(e) => setNext({ ...next, at: e.target.value, label: null })} /></label>
        <label className="f">Channel<select value={next.channel} onChange={(e) => setNext({ ...next, channel: e.target.value })}>{CHANNELS.map((c) => <option key={c}>{c}</option>)}</select></label>
        <label className="f full">Title<input value={next.title} onChange={(e) => setNext({ ...next, title: e.target.value })} /></label>
      </div>}</>}
      <div className="modal-actions"><button onClick={onClose}>Skip</button><button className="primary" onClick={save}>Save</button></div>
    </Modal>
  )
}

export function RecordingPlayer({ id }) {
  const [src, setSrc] = useState(null)
  const [err, setErr] = useState(null)
  const load = async () => {
    try {
      const r = await fetch(`/api/calls/${id}/recording`, { headers: { Authorization: `Bearer ${auth.token}` } })
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || 'Recording unavailable')
      setSrc(URL.createObjectURL(await r.blob()))
    } catch (e) { setErr(e.message) }
  }
  useEffect(() => () => src && URL.revokeObjectURL(src), [src])
  if (err) return <span className="small muted">{err}</span>
  return src ? <audio controls autoPlay src={src} style={{ height: 32, maxWidth: '100%' }} /> : <button className="sm" onClick={load}>▶ Play recording</button>
}

// ---------------------------------------------------------------- WhatsApp
export function WhatsAppButton({ contact, dealId, small, label = 'WhatsApp', onDone }) {
  const [open, setOpen] = useState(false)
  const { cfg } = useApp()
  if (!cfg.features?.conversations) return null
  if (!contact?.phone) return <button className={small ? 'sm' : ''} disabled title="No phone number on this contact">💬 {label}</button>
  return (
    <>
      <button className={`${small ? 'sm' : ''} wa-btn`} onClick={() => setOpen(true)}>💬 {label}</button>
      {open && <Modal title={`WhatsApp · ${contact.name}`} onClose={() => { setOpen(false); onDone?.() }} wide><WhatsAppThread contactId={contact.id} dealId={dealId} /></Modal>}
    </>
  )
}

export function WhatsAppThread({ contactId, dealId, onChange }) {
  const [t, reload] = useLoad(`/whatsapp/thread/${contactId}`)
  const [templates] = useLoad('/whatsapp/templates')
  const [text, setText] = useState('')
  const [tpl, setTpl] = useState('')
  const [params, setParams] = useState([])
  const [busy, setBusy] = useState(false)
  const end = useRef(null)
  const act = useAction()
  useEffect(() => { end.current?.scrollIntoView({ block: 'nearest' }) }, [t])
  useEffect(() => { const i = setInterval(reload, 15000); return () => clearInterval(i) }, [reload])
  if (!t) return <div className="empty">Loading…</div>
  const template = (templates || []).find((x) => x.id === Number(tpl))
  const useTemplate = !t.window_open || !!tpl
  const send = async () => {
    setBusy(true)
    try {
      await act(() => api.post('/whatsapp/send', { contact_id: contactId, deal_id: dealId, text: useTemplate && tpl ? null : text, template_id: tpl || null, params }), 'Sent')
      setText(''); setTpl(''); setParams([]); reload(); onChange?.()
    } finally { setBusy(false) }
  }
  const preview = template ? params.reduce((b, p, i) => b.replace(`{{${i + 1}}}`, p || `{{${i + 1}}}`), template.body) : ''
  return (
    <div className="wa">
      <div className="row" style={{ justifyContent: 'space-between', marginBottom: 8 }}>
        <span className="muted small">{t.contact.account} · {t.contact.phone}</span>
        <span className="row">
          <Badge s={t.window_open ? '24h window open' : 'Template required'} tone={t.window_open ? 'green' : 'amber'} />
          <Badge s={t.contact.whatsapp_opt_in ? 'Opted in' : 'No opt-in'} tone={t.contact.whatsapp_opt_in ? 'teal' : 'red'} />
        </span>
      </div>
      <div className="wa-msgs">
        {t.messages.length === 0 && <div className="empty">No messages yet.</div>}
        {t.messages.map((m) => (
          <div key={m.id} className={`bubble ${m.direction}`}>
            {m.template && <div className="small muted">Template: {m.template}</div>}
            <div style={{ whiteSpace: 'pre-wrap' }}>{m.body}</div>
            <div className="small muted" style={{ textAlign: 'right' }}>{fromUtc(m.created_at).toLocaleString('en-GB', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })}
              {m.direction === 'outbound' && <> · {m.user} · {m.status}</>}</div>
          </div>
        ))}
        <div ref={end} />
      </div>
      {!t.window_open && <div className="alert" style={{ margin: '10px 0' }}>More than 24 hours since {t.contact.name}'s last message, so WhatsApp only allows an approved template.
        {!t.contact.whatsapp_opt_in && <> They haven't opted in yet: record their consent on the account page first.</>}</div>}
      <div className="wa-compose">
        <select value={tpl} onChange={(e) => { setTpl(e.target.value); setParams([]) }} style={{ maxWidth: 240 }}>
          <option value="">{t.window_open ? 'Free text' : 'Choose a template…'}</option>
          {(templates || []).filter((x) => x.active).map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
        </select>
        {template ? (
          <div style={{ flex: 1, display: 'grid', gap: 6 }}>
            {Array.from({ length: template.params }).map((_, i) => <input key={i} placeholder={`Value for {{${i + 1}}}`} value={params[i] || ''}
              onChange={(e) => { const p = [...params]; p[i] = e.target.value; setParams(p) }} />)}
            <div className="small muted">Preview: {preview}</div>
          </div>
        ) : (
          <textarea style={{ flex: 1, minHeight: 44 }} disabled={!t.window_open} placeholder={t.window_open ? 'Type a message' : 'Choose a template to start the conversation'}
            value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && text.trim()) send() }} />
        )}
        <button className="primary" disabled={busy || (template ? template.params > params.filter(Boolean).length : !text.trim())} onClick={send}>Send</button>
      </div>
      {t.mode !== 'live' && (
        <div className="row small muted" style={{ marginTop: 8 }}>WhatsApp is in mock mode.
          <button className="sm" onClick={async () => { await act(() => api.post('/whatsapp/simulate-inbound', { contact_id: contactId, text: 'Thanks, received. Can we speak tomorrow?' }), 'Simulated a client reply'); reload(); onChange?.() }}>Simulate a client reply</button></div>
      )}
    </div>
  )
}

// ---------------------------------------------------------------- follow-ups
export function FollowUpForm({ initial = {}, contacts, onClose, onSaved }) {
  const act = useAction()
  const { user } = useApp()
  const [users] = useLoad('/users')
  return (
    <FormModal title={initial.id ? 'Edit follow-up' : 'New follow-up'} onClose={onClose} submitLabel="Save follow-up"
      initial={{ channel: 'Call', due_local: localInput(atTime(1, 10)), owner_id: user.id, ...initial, due_local: initial.due_at ? localInput(fromUtc(initial.due_at)) : localInput(atTime(1, 10)) }}
      fields={[
        { k: 'title', label: 'What needs to happen', required: true, full: true },
        { k: 'due_local', label: 'Due', type: 'datetime-local', required: true },
        { k: 'channel', label: 'Channel', type: 'select', options: CHANNELS.map((c) => ({ v: c, l: c })) },
        ...(contacts?.length ? [{ k: 'contact_id', label: 'Contact', type: 'select', num: true, options: contacts.map((c) => ({ v: c.id, l: c.name })) }] : []),
        { k: 'owner_id', label: 'Owner', type: 'select', num: true, options: (users || []).filter((u) => ['sales', 'pmo', 'finance', 'admin'].includes(u.role)).map((u) => ({ v: u.id, l: u.name })) },
        { k: 'repeat_every_days', label: 'Repeat every (days)', type: 'number', help: 'Custom cadence, e.g. 7 = weekly until the deal closes' },
        { k: 'repeat_until', label: 'Repeat until', type: 'date' },
        { k: 'notes', label: 'Notes', type: 'textarea', full: true },
      ]}
      onSubmit={async ({ due_local, ...v }) => {
        const body = { ...v, due_at: toUtc(due_local) }
        await act(() => (initial.id ? api.put(`/follow-ups/${initial.id}`, body) : api.post('/follow-ups', body)), 'Follow-up saved')
        onSaved?.(); onClose()
      }} />
  )
}

export function FollowUpCard({ f, onChange, compact }) {
  const [done, setDone] = useState(false)
  const [edit, setEdit] = useState(false)
  const act = useAction()
  const contact = f.contact_id ? { id: f.contact_id, name: f.contact, phone: f.contact_phone } : null
  return (
    <div className={`fu-card ${f.bucket?.toLowerCase() || ''}`}>
      <div className="row" style={{ justifyContent: 'space-between', alignItems: 'flex-start' }}>
        <div style={{ minWidth: 0 }}>
          <div className="fu-title">{f.title}</div>
          <div className="small muted">{[f.account, f.contact, f.deal_stage].filter(Boolean).join(' · ')}</div>
        </div>
        <Badge s={f.channel} tone="blue" />
      </div>
      <div className="row small" style={{ margin: '6px 0 8px', gap: 6 }}>
        <span className={f.bucket === 'Overdue' ? 'badge red' : f.bucket === 'Today' ? 'badge amber' : 'badge'}>{fromUtc(f.due_at).toLocaleString('en-GB', { weekday: 'short', day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })}</span>
        {f.repeat_every_days && <span className="badge teal">every {f.repeat_every_days} d</span>}
        {!compact && f.owner && <span className="muted">{f.owner}</span>}
      </div>
      <div className="fu-actions">
        {contact && <CallButton contact={contact} dealId={f.deal_id} small onDone={onChange} />}
        {contact && <WhatsAppButton contact={contact} dealId={f.deal_id} small onDone={onChange} />}
        <button className="sm primary" onClick={() => setDone(true)}>✓ Done</button>
        <button className="sm" onClick={async () => { await act(() => api.put(`/follow-ups/${f.id}`, { snooze_days: 1 }), 'Snoozed to tomorrow'); onChange?.() }}>Snooze 1d</button>
        {!compact && <button className="sm" onClick={() => setEdit(true)}>Edit</button>}
      </div>
      {done && <FormModal title="Mark follow-up done" submitLabel="Done" onClose={() => setDone(false)} initial={{ next_local: '' }}
        fields={[{ k: 'outcome', label: 'Outcome', type: 'textarea', full: true },
          { k: 'next_local', label: 'Schedule a next follow-up (optional)', type: 'datetime-local', help: f.repeat_every_days ? `Recurring: the next one is created automatically in ${f.repeat_every_days} days` : '' }]}
        onSubmit={async (v) => {
          await act(() => api.post(`/follow-ups/${f.id}/complete`, { outcome: v.outcome, next: v.next_local ? { due_at: toUtc(v.next_local) } : null }), 'Follow-up done')
          setDone(false); onChange?.()
        }} />}
      {edit && <FollowUpForm initial={f} onClose={() => setEdit(false)} onSaved={onChange} />}
    </div>
  )
}

// ---------------------------------------------------------------- my profile (own phone for the dialer, password)
export function ProfileModal({ onClose }) {
  const { user, setUser, toast, cfg } = useApp()
  const [phone, setPhone] = useState(user.phone || '')
  const [pw, setPw] = useState({ current_password: '', new_password: '' })
  const save = async () => {
    try {
      const u = await api.put('/auth/me', { phone, ...(pw.new_password ? pw : {}) })
      setUser(u); toast('Profile saved'); onClose()
    } catch (e) { toast(e.message, true) }
  }
  return (
    <Modal title="My profile" onClose={onClose}>
      <div className="form">
        <label className="f full">{cfg.features?.conversations ? 'My phone number (the dialer rings this first)' : 'My phone number'}<input value={phone} placeholder="+91 98xxxxxxxx" onChange={(e) => setPhone(e.target.value)} /></label>
        <label className="f">Current password<input type="password" value={pw.current_password} onChange={(e) => setPw({ ...pw, current_password: e.target.value })} /></label>
        <label className="f">New password<input type="password" value={pw.new_password} onChange={(e) => setPw({ ...pw, new_password: e.target.value })} /></label>
      </div>
      <div className="modal-actions"><button onClick={onClose}>Cancel</button><button className="primary" onClick={save}>Save</button></div>
    </Modal>
  )
}
