import { useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../api'
import { ENTITIES, useApp } from './ui'

/**
 * Searchable account lookup, the way CRMs do it: type to search existing accounts;
 * if the client is new, "+ Create ... as new account" opens a quick-create form inline,
 * with a duplicate check ("Did you mean ...?") before anything is created.
 */
export default function AccountPicker({ value, accounts, users, onChange, onCreated, required }) {
  const { user, cfg } = useApp()
  const zoho = cfg?.crm_source === 'zoho_crm'
  const selected = useMemo(() => (accounts || []).find((a) => a.id === value), [accounts, value])
  const [text, setText] = useState(selected?.name || '')
  const [open, setOpen] = useState(false)
  const [hi, setHi] = useState(0)
  const [creating, setCreating] = useState(null) // quick-create form values
  const [similar, setSimilar] = useState([])
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const box = useRef(null)

  useEffect(() => { if (selected) setText(selected.name) }, [selected])
  useEffect(() => {
    const close = (e) => { if (box.current && !box.current.contains(e.target)) setOpen(false) }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [])

  const q = text.trim().toLowerCase()
  const matches = (accounts || []).filter((a) => !q || a.name.toLowerCase().includes(q) || (a.country || '').toLowerCase().includes(q)).slice(0, 8)
  const exact = (accounts || []).some((a) => a.name.toLowerCase() === q)
  const options = [...matches.map((a) => ({ kind: 'acc', a })), ...(!exact && !zoho ? [{ kind: 'new' }] : [])]

  const pick = (a) => { onChange(a.id, a); setText(a.name); setOpen(false); setCreating(null) }

  const startCreate = async () => {
    const name = text.trim()
    setOpen(false); setError(null)
    setCreating({ name, entity_code: 'UK', account_head_id: user.role === 'sales' ? user.id : undefined })
    setSimilar(name ? await api.get(`/crm/accounts/similar?name=${encodeURIComponent(name)}`).catch(() => []) : [])
  }

  const create = async (force = false) => {
    setBusy(true); setError(null)
    try {
      const a = await api.post('/crm/accounts', { ...creating, force })
      await onCreated?.(a)
      pick(a)
    } catch (e) {
      setError(e.message)
      if (/already exists/.test(e.message)) setSimilar(await api.get(`/crm/accounts/similar?name=${encodeURIComponent(creating.name)}`).catch(() => []))
    } finally { setBusy(false) }
  }

  const key = (e) => {
    if (e.key === 'Enter') e.preventDefault() // never submit the surrounding deal form from the search box
    if (!open && (e.key === 'ArrowDown' || e.key === 'Enter')) { setOpen(true); return }
    if (e.key === 'ArrowDown') { e.preventDefault(); setHi((h) => Math.min(h + 1, options.length - 1)) }
    if (e.key === 'ArrowUp') { e.preventDefault(); setHi((h) => Math.max(h - 1, 0)) }
    if (e.key === 'Enter' && open) { e.preventDefault(); const o = options[hi]; if (o) (o.kind === 'acc' ? pick(o.a) : startCreate()) }
    if (e.key === 'Escape') setOpen(false)
  }

  const setC = (k, v) => setCreating((c) => ({ ...c, [k]: v }))

  return (
    <div ref={box} className="acc-picker">
      <input value={text} placeholder="Search accounts or type a new client name…" required={required && !value}
        onFocus={() => setOpen(true)} onKeyDown={key}
        onChange={(e) => { setText(e.target.value); setOpen(true); setHi(0); setCreating(null); setError(null); if (value) onChange(null, null) }} />
      {open && !creating && (
        <div className="acc-menu">
          {matches.length === 0 && q && <div className="acc-empty">No account matches “{text.trim()}”.{zoho && ' Accounts come from Zoho CRM: add it there and sync.'}</div>}
          {options.map((o, i) => o.kind === 'acc' ? (
            <div key={o.a.id} className={`acc-opt ${i === hi ? 'hi' : ''}`} onMouseEnter={() => setHi(i)} onMouseDown={(e) => { e.preventDefault(); pick(o.a) }}>
              <b>{o.a.name}</b><span className="muted small">{[o.a.industry, o.a.country].filter(Boolean).join(' · ')}</span>
            </div>
          ) : (
            <div key="new" className={`acc-opt acc-new ${i === hi ? 'hi' : ''}`} onMouseEnter={() => setHi(i)} onMouseDown={(e) => { e.preventDefault(); startCreate() }}>
              + {q ? <>Create “{text.trim()}” as a new account</> : 'Create a new account'}
            </div>
          ))}
        </div>
      )}
      {creating && (
        <div className="acc-create" onKeyDown={(e) => { if (e.key === 'Enter' && e.target.tagName === 'INPUT') { e.preventDefault(); create(false) } }}>
          <div className="row" style={{ justifyContent: 'space-between' }}><b>New account</b>
            <button type="button" className="link" onClick={() => setCreating(null)}>Cancel</button></div>
          {similar.length > 0 && (
            <div className="alert" style={{ margin: '8px 0' }}>
              Did you mean an existing account?
              <div className="row" style={{ marginTop: 6 }}>
                {similar.map((s) => <button type="button" key={s.id} className="sm" onClick={() => pick((accounts || []).find((a) => a.id === s.id) || s)}>Use {s.name}</button>)}
              </div>
            </div>
          )}
          <div className="form" style={{ marginTop: 8 }}>
            <label className="f full">Account name *<input value={creating.name} onChange={(e) => setC('name', e.target.value)}
              onBlur={async (e) => setSimilar(e.target.value.trim() ? await api.get(`/crm/accounts/similar?name=${encodeURIComponent(e.target.value)}`).catch(() => []) : [])} /></label>
            <label className="f">Industry<input value={creating.industry || ''} onChange={(e) => setC('industry', e.target.value)} /></label>
            <label className="f">Country<input value={creating.country || ''} onChange={(e) => setC('country', e.target.value)} /></label>
            <label className="f">Billing entity<select value={creating.entity_code} onChange={(e) => setC('entity_code', e.target.value)}>
              {ENTITIES.map((o) => <option key={o.v} value={o.v}>{o.l}</option>)}</select></label>
            <label className="f">Account Head<select value={creating.account_head_id || ''} onChange={(e) => setC('account_head_id', e.target.value ? Number(e.target.value) : null)}>
              <option value="">— select —</option>
              {(users || []).filter((u) => ['sales', 'admin'].includes(u.role)).map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}</select></label>
          </div>
          {error && <div className="alert" style={{ marginTop: 8, background: 'var(--red-soft)', color: 'var(--red)' }}>{error}</div>}
          <div className="row" style={{ justifyContent: 'flex-end', marginTop: 10 }}>
            {error && /already exists/.test(error) && <button type="button" disabled={busy} onClick={() => create(true)}>Create a separate account anyway</button>}
            <button type="button" className="primary" disabled={busy || !creating.name?.trim()} onClick={() => create(false)}>{busy ? 'Creating…' : 'Create account and use it'}</button>
          </div>
          <p className="small muted" style={{ margin: '6px 0 0' }}>Contacts, website and procurement details can be added later on the account page.</p>
        </div>
      )}
    </div>
  )
}
