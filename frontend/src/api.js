const KEY = 'p360_token'

export const auth = {
  get token() { try { return localStorage.getItem(KEY) } catch { return null } },
  set(token) { try { token ? localStorage.setItem(KEY, token) : localStorage.removeItem(KEY) } catch { /* storage unavailable */ } },
}

async function request(method, path, body, isForm) {
  const headers = {}
  if (auth.token) headers.Authorization = `Bearer ${auth.token}`
  if (body && !isForm) headers['Content-Type'] = 'application/json'
  const res = await fetch(`/api${path}`, { method, headers, body: isForm ? body : body ? JSON.stringify(body) : undefined })
  if (res.status === 401 && path !== '/auth/login') {
    auth.set(null)
    window.location.href = '/login'
    return
  }
  const ct = res.headers.get('content-type') || ''
  const data = ct.includes('json') ? await res.json() : await res.text()
  if (!res.ok) {
    const msg = typeof data === 'object' ? (typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail)) : data
    throw new Error(msg || res.statusText)
  }
  return data
}

export const api = {
  get: (p) => request('GET', p),
  post: (p, b = {}) => request('POST', p, b),
  put: (p, b) => request('PUT', p, b),
  del: (p) => request('DELETE', p),
  upload: (p, file) => { const f = new FormData(); f.append('file', file); return request('POST', p, f, true) },
  // opens an HTML document (SOW / invoice) in a new tab with auth
  async openDoc(p) {
    // Open the window first (inside the click) so pop-up blockers allow it, then point it at the document.
    // The document is shown from a blob URL, never written into the page, and the server's document
    // carries a policy that blocks all scripts in it.
    const w = window.open('', '_blank')
    const html = await request('GET', p)
    const url = URL.createObjectURL(new Blob([html], { type: 'text/html' }))
    if (w) w.location.replace(url)
    else window.open(url, '_blank', 'noopener')
    setTimeout(() => URL.revokeObjectURL(url), 60000)
  },
  async download(p, filename) {
    const res = await fetch(`/api${p}`, { headers: { Authorization: `Bearer ${auth.token}` } })
    const blob = await res.blob()
    const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = filename; a.click()
  },
}

export const fmt = {
  money: (v, cur = 'GBP') => {
    if (v === null || v === undefined || v === '') return '—'
    try { return new Intl.NumberFormat('en-GB', { style: 'currency', currency: cur, maximumFractionDigits: 0 }).format(v) }
    catch { return `${cur} ${Number(v).toLocaleString()}` }
  },
  num: (v, d = 1) => (v === null || v === undefined ? '—' : Number(v).toLocaleString('en-GB', { maximumFractionDigits: d })),
  pct: (v) => (v === null || v === undefined ? '—' : `${Number(v).toFixed(1)}%`),
  date: (v) => (v ? new Date(v).toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' }) : '—'),
  month: (m) => { if (!m) return '—'; const [y, mo] = m.split('-'); return new Date(+y, +mo - 1, 1).toLocaleDateString('en-GB', { month: 'short', year: '2-digit' }) },
}

export const thisMonth = () => new Date().toISOString().slice(0, 7)
export const lastMonth = () => { const d = new Date(); d.setDate(1); d.setMonth(d.getMonth() - 1); return d.toISOString().slice(0, 7) }
