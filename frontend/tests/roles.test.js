import { describe, expect, it } from 'vitest'
import { hasRole, hasTitle } from '../src/roles'

describe('roles', () => {
  it('matches any of the given roles', () => {
    expect(hasRole({ role: 'finance' }, 'admin', 'finance')).toBe(true)
    expect(hasRole({ role: 'sales' }, 'admin', 'finance')).toBe(false)
  })
  it('is false with no user', () => {
    expect(hasRole(null, 'admin')).toBe(false)
    expect(hasTitle(undefined, 'PMO Head')).toBe(false)
  })
  it('matches titles', () => {
    expect(hasTitle({ title: 'PMO Head' }, 'PMO Head')).toBe(true)
    expect(hasTitle({ title: 'SOW Lead' }, 'PMO Head')).toBe(false)
  })
})
