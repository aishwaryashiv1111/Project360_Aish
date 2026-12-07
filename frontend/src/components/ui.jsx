import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { api } from '../api'

// ---------------------------------------------------------------- app context (user + toast)
export const AppCtx = createContext({ user: null, toast: () => {} })
export const useApp = () => useContext(AppCtx)

export function Toast({ msg, err, onDone }) {
  useEffect(() => { const t = setTimeout(onDone, err ? 6000 : 3000); return () => clearTimeout(t) }, [msg, err, onDone])
  return msg ? <div className={`toast ${err ? 'err' : ''}`}>{msg}</div> : null
}

// ---------------------------------------------------------------- data loading
export function useLoad(path, deps = []) {
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  const reload = useCallback(() => {
    if (!path) return
    api.get(path).then((d) => { setData(d); setError(null) }).catch((e) => setError(e.message))
  }, [path])
  useEffect(() => { reload() }, [reload, ...deps])
  return [data, reload, error]
}

// wraps an async action with toast feedback
export function useAction() {
  const { toast } = useApp()
  return async (fn, okMsg) => {
    try { const r = await fn(); if (okMsg) toast(okMsg); return r } catch (e) { toast(e.message, true); throw e }
  }
}

// ---------------------------------------------------------------- display
const TONE = {
  'Closed-Won': 'green', 'Closed-Lost': 'red', Signed: 'green', Approved: 'green', Received: 'green', Paid: 'green', Active: 'green',
  Accepted: 'green', Completed: 'teal', Invoiced: 'blue', Submitted: 'blue', 'GRN Approved': 'teal', 'Milestone Submitted': 'teal',
  'Sent to Client': 'blue', 'In Review': 'amber', 'Awaiting Client Approval': 'amber', Requested: 'amber', New: 'amber',
  'SOW Lead Reviewed': 'teal', 'PMO Lead Reviewed': 'teal', Draft: '', Rejected: 'red', Cancelled: 'red', Negotiation: 'blue',
  Proposal: 'blue', Initiated: 'amber', success: 'green', error: 'red',
}
export const Badge = ({ s, tone }) => <span className={`badge ${tone ?? TONE[s] ?? ''}`}>{s}</span>

export function Flow({ steps, current }) {
  const idx = steps.indexOf(current)
  return (
    <div className="flow">
      {steps.map((s, i) => (
        <span key={s} className="row" style={{ gap: 4 }}>
          <span className={`step ${i < idx ? 'done' : i === idx ? 'cur' : ''}`}>{s}</span>
          {i < steps.length - 1 && <span className="arrow">›</span>}
        </span>
      ))}
    </div>
  )
}

export function Kpi({ label, value, sub, warn }) {
  return (
    <div className={`card kpi ${warn ? 'warn' : ''}`}>
      <div className="label">{label}</div>
      <div className="value">{value}</div>
      {sub && <div className="sub">{sub}</div>}
    </div>
  )
}

export function Table({ cols, rows, empty = 'Nothing here yet', onRow, foot }) {
  if (!rows) return <div className="empty">Loading…</div>
  return (
    <div className="tablewrap">
      <table>
        <thead><tr>{cols.map((c, ci) => <th key={`${ci}-${c.k || c.h}`} className={c.n ? 'n' : ''}>{c.h}</th>)}</tr></thead>
        <tbody>
          {rows.length === 0 && <tr><td colSpan={cols.length} className="empty">{empty}</td></tr>}
          {rows.map((r, i) => (
            <tr key={r.id ?? i} onClick={onRow ? () => onRow(r) : undefined} style={onRow ? { cursor: 'pointer' } : undefined}>
              {cols.map((c, ci) => <td key={`${ci}-${c.k || c.h}`} className={c.n ? 'n' : ''}>{c.r ? c.r(r) : r[c.k]}</td>)}
            </tr>
          ))}
          {foot}
        </tbody>
      </table>
    </div>
  )
}

export function Tabs({ tabs, on, set }) {
  return <div className="tabs">{tabs.map((t) => <button key={t} className={on === t ? 'on' : ''} onClick={() => set(t)}>{t}</button>)}</div>
}

export function Modal({ title, children, onClose, wide }) {
  return (
    <div className="modal-bg" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`modal ${wide ? 'wide' : ''}`}>
        <div className="row" style={{ justifyContent: 'space-between', marginBottom: 14 }}>
          <h2 style={{ margin: 0 }}>{title}</h2>
          <button className="link" onClick={onClose}>Close</button>
        </div>
        {children}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------- forms
// fields: [{k, label, type: text|number|date|select|textarea, options:[{v,l}] , full, required}]
export function FormModal({ title, fields, initial = {}, onSubmit, onClose, submitLabel = 'Save', wide }) {
  const [v, setV] = useState(initial)
  const [busy, setBusy] = useState(false)
  const set = (k, x) => setV((o) => ({ ...o, [k]: x }))
  const submit = async (e) => {
    e.preventDefault(); setBusy(true)
    try { await onSubmit(v) } finally { setBusy(false) }
  }
  return (
    <Modal title={title} onClose={onClose} wide={wide}>
      <form className="form" onSubmit={submit}>
        {fields.map((f) => { const Tag = f.type === 'custom' ? 'div' : 'label'; return (
          <Tag key={f.k} className={`f ${f.full ? 'full' : ''}`}>
            {f.label}{f.required && ' *'}
            <Field f={f} value={v[f.k]} onChange={(x) => set(f.k, x)} values={v} set={set} />
            {f.help && <span className="muted small" style={{ fontWeight: 400 }}>{f.help}</span>}
          </Tag>
        ) })}
        <div className="modal-actions full">
          <button type="button" onClick={onClose}>Cancel</button>
          <button className="primary" disabled={busy}>{busy ? 'Saving…' : submitLabel}</button>
        </div>
      </form>
    </Modal>
  )
}

export function Field({ f, value, onChange, values, set }) {
  if (f.type === 'custom') return f.render({ value, onChange, values, set })
  const common = { value: value ?? '', required: f.required, placeholder: f.placeholder }
  if (f.type === 'select')
    return (
      <select {...common} onChange={(e) => onChange(f.num ? (e.target.value ? Number(e.target.value) : null) : e.target.value)}>
        <option value="">{f.placeholder || '— select —'}</option>
        {f.options.map((o) => <option key={o.v} value={o.v}>{o.l}</option>)}
      </select>
    )
  if (f.type === 'textarea') return <textarea {...common} onChange={(e) => onChange(e.target.value)} />
  if (f.type === 'checkbox') return <input type="checkbox" checked={!!value} style={{ width: 'auto' }} onChange={(e) => onChange(e.target.checked)} />
  return <input {...common} type={f.type || 'text'} step={f.type === 'number' ? 'any' : undefined}
    onChange={(e) => onChange(f.type === 'number' ? (e.target.value === '' ? null : Number(e.target.value)) : e.target.value)} />
}

export const CURRENCIES = ['GBP', 'USD', 'INR', 'AED', 'EUR'].map((c) => ({ v: c, l: c }))
export const ENTITIES = [['UK', 'United Kingdom'], ['US', 'USA'], ['IN', 'India'], ['AE', 'UAE']].map(([v, l]) => ({ v, l: `${v} · ${l}` }))
export const opts = (rows, label = 'name', value = 'id') => (rows || []).map((r) => ({ v: r[value], l: typeof label === 'function' ? label(r) : r[label] }))
