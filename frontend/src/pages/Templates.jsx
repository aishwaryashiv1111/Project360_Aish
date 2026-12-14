import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, fmt } from '../api'
import { Badge, Modal, Table, Tabs, opts, useAction, useLoad } from '../components/ui'
import { SowTrackerButton, SowTrackerImportButton } from '../components/ClientOutputs'

const MODELS = ['Time & Material', 'Fixed Price', 'Milestone', 'Retainer']

export function Sows() {
  const [rows] = useLoad('/sows')
  const [accounts] = useLoad('/crm/accounts')
  const [tab, setTab] = useState('All')
  const nav = useNavigate()
  const filt = { All: () => true, 'In progress': (s) => !['Signed'].includes(s.status), Signed: (s) => s.status === 'Signed' }[tab]
  return (
    <>
      <div className="page-head"><div><h1>Statements of work</h1><p>New SOWs are created from a project (PMO inbox → project → New SOW).</p></div>
        <div className="row"><SowTrackerImportButton accounts={accounts} /><SowTrackerButton accounts={accounts} /></div></div>
      <Tabs tabs={['All', 'In progress', 'Signed']} on={tab} set={setTab} />
      <div className="card flush">
        <Table rows={rows?.filter(filt)} onRow={(s) => nav(`/sows/${s.id}`)} cols={[
          { h: 'Number', r: (s) => <b>{s.number}</b> }, { h: 'Title', k: 'title' }, { h: 'Account', k: 'account' },
          { h: 'Type', k: 'sow_type' }, { h: 'Billing', k: 'billing_model' }, { h: 'Term', r: (s) => `${fmt.date(s.start_date)} – ${fmt.date(s.end_date)}` },
          { h: 'Value', n: 1, r: (s) => fmt.money(s.value, s.currency) }, { h: 'Status', r: (s) => <Badge s={s.status} /> },
          { h: 'Division', k: 'client_division' }, { h: 'Client ref', r: (s) => (s.client_ref || s.fieldglass_sow_id || '—').split('\n')[0] }, { h: 'PO', r: (s) => s.po_status ? <Badge s={s.po_status} /> : '—' },
        ]} />
      </div>
    </>
  )
}

export function Templates() {
  const [rows, reload] = useLoad('/sow-templates')
  const [edit, setEdit] = useState(null)
  const act = useAction()
  return (
    <>
      <div className="page-head">
        <div><h1>SOW templates</h1><p>Sandhata standard templates and client-mandated templates (e.g. a client’s own SOW layout). Use <span className="mono">{'{{merge_fields}}'}</span> to pull CRM and project data in.</p></div>
        <button className="primary" onClick={() => setEdit({ name: '', billing_model: 'Time & Material', sections: [{ title: 'Scope', body: '' }], active: true })}>New template</button>
      </div>
      <div className="card flush">
        <Table rows={rows} cols={[
          { h: 'Template', r: (t) => <b>{t.name}</b> }, { h: 'Client', r: (t) => t.account || <span className="muted">All clients</span> },
          { h: 'Billing model', k: 'billing_model' }, { h: 'Sections', n: 1, r: (t) => t.sections.length },
          { h: 'Status', r: (t) => <Badge s={t.active ? 'Active' : 'Inactive'} tone={t.active ? 'green' : ''} /> },
          { h: '', r: (t) => <div className="row"><button className="sm" onClick={() => setEdit(t)}>Edit</button>
            <button className="sm" onClick={async () => { await act(() => api.post(`/sow-templates/${t.id}/clone`), 'Template copied'); reload() }}>Copy</button></div> },
        ]} />
      </div>
      {edit && <TemplateEditor t={edit} onClose={() => { setEdit(null); reload() }} />}
    </>
  )
}

function TemplateEditor({ t, onClose }) {
  const [v, setV] = useState(t)
  const [fields] = useLoad('/sow-templates/merge-fields')
  const [accounts] = useLoad('/crm/accounts')
  const focus = useRef({ i: 0, el: null })
  const act = useAction()
  const set = (k, x) => setV((o) => ({ ...o, [k]: x }))
  const setSec = (i, k, x) => set('sections', v.sections.map((s, j) => (j === i ? { ...s, [k]: x } : s)))
  const insert = (f) => {
    const { i, el } = focus.current
    const tag = `{{${f}}}`
    const body = v.sections[i]?.body || ''
    const pos = el ? el.selectionStart : body.length
    setSec(i, 'body', body.slice(0, pos) + tag + body.slice(pos))
  }
  const save = async () => {
    const body = { ...v, account_id: v.account_id || null }
    await act(() => (v.id ? api.put(`/sow-templates/${v.id}`, body) : api.post('/sow-templates', body)), 'Template saved')
    onClose()
  }
  return (
    <Modal title={v.id ? `Edit template: ${t.name}` : 'New template'} onClose={onClose} wide>
      <div className="form" style={{ marginBottom: 14 }}>
        <label className="f">Name<input value={v.name} onChange={(e) => set('name', e.target.value)} /></label>
        <label className="f">Billing model<select value={v.billing_model} onChange={(e) => set('billing_model', e.target.value)}>{MODELS.map((m) => <option key={m}>{m}</option>)}</select></label>
        <label className="f">Client (leave empty for all clients)<select value={v.account_id || ''} onChange={(e) => set('account_id', e.target.value ? Number(e.target.value) : null)}>
          <option value="">All clients</option>{opts(accounts).map((o) => <option key={o.v} value={o.v}>{o.l}</option>)}</select></label>
        <label className="f">Active<select value={v.active ? '1' : '0'} onChange={(e) => set('active', e.target.value === '1')}><option value="1">Active</option><option value="0">Inactive</option></select></label>
        <label className="f full">Description<input value={v.description || ''} onChange={(e) => set('description', e.target.value)} /></label>
      </div>
      <h3>Merge fields (click to insert at the cursor)</h3>
      <div className="chips" style={{ marginBottom: 14 }}>{(fields || []).map((f) => <button key={f} className="chip" onClick={() => insert(f)}>{`{{${f}}}`}</button>)}</div>
      {v.sections.map((s, i) => (
        <div className="section-edit" key={i}>
          <div className="row" style={{ marginBottom: 6 }}>
            <input value={s.title} onChange={(e) => setSec(i, 'title', e.target.value)} style={{ fontWeight: 600, flex: 1 }} />
            <button className="sm" disabled={i === 0} onClick={() => { const a = [...v.sections]; [a[i - 1], a[i]] = [a[i], a[i - 1]]; set('sections', a) }}>↑</button>
            <button className="sm" disabled={i === v.sections.length - 1} onClick={() => { const a = [...v.sections]; [a[i + 1], a[i]] = [a[i], a[i + 1]]; set('sections', a) }}>↓</button>
            <button className="sm danger" onClick={() => set('sections', v.sections.filter((_, j) => j !== i))}>Remove</button>
          </div>
          <textarea value={s.body} onFocus={(e) => { focus.current = { i, el: e.target } }} onSelect={(e) => { focus.current = { i, el: e.target } }} onChange={(e) => setSec(i, 'body', e.target.value)} />
        </div>
      ))}
      <button onClick={() => set('sections', [...v.sections, { title: 'New section', body: '' }])}>Add section</button>
      <div className="modal-actions"><button onClick={onClose}>Cancel</button><button className="primary" onClick={save}>Save template</button></div>
    </Modal>
  )
}

export function useDebounced(value, ms = 400) {
  const [v, setV] = useState(value)
  useEffect(() => { const t = setTimeout(() => setV(value), ms); return () => clearTimeout(t) }, [value, ms])
  return v
}
