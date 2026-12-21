import { describe, expect, it } from 'vitest'
import { dur, fromUtc, localInput, toUtc } from '../src/components/Comms'
import { CURRENCIES, ENTITIES, opts } from '../src/components/ui'

describe('opts', () => {
  it('maps rows to select options by name and id', () => {
    expect(opts([{ id: 1, name: 'Alpha Rail' }, { id: 2, name: 'Beta Bank' }]))
      .toEqual([{ v: 1, l: 'Alpha Rail' }, { v: 2, l: 'Beta Bank' }])
  })
  it('takes another label field, a label function or another value field', () => {
    expect(opts([{ code: 'UK', title: 'United Kingdom' }], 'title', 'code')).toEqual([{ v: 'UK', l: 'United Kingdom' }])
    expect(opts([{ id: 7, first: 'Ada', last: 'Lane' }], (r) => `${r.first} ${r.last}`)).toEqual([{ v: 7, l: 'Ada Lane' }])
  })
  it('gives no options while the rows are loading', () => {
    expect(opts(null)).toEqual([])
    expect(opts(undefined)).toEqual([])
  })
})

describe('reference lists', () => {
  it('lists the billing currencies and entities', () => {
    expect(CURRENCIES.map((c) => c.v)).toEqual(['GBP', 'USD', 'INR', 'AED', 'EUR'])
    expect(ENTITIES).toContainEqual({ v: 'UK', l: 'UK · United Kingdom' })
  })
})

describe('call and time helpers', () => {
  it('formats a call duration as minutes and seconds', () => {
    expect(dur(125)).toBe('2m 05s')
    expect(dur(0)).toBe('0m 00s')
    expect(dur(null)).toBe('0m 00s')
  })
  it('reads API times as UTC, with or without the Z', () => {
    expect(fromUtc('2026-11-30T09:15:00').toISOString()).toBe('2026-11-30T09:15:00.000Z')
    expect(fromUtc('2026-11-30T09:15:00Z').toISOString()).toBe('2026-11-30T09:15:00.000Z')
  })
  it('round-trips a datetime-local value to UTC for the API', () => {
    const d = new Date(2026, 10, 30, 10, 0, 0)  // 30 Nov 2026 10:00 local time
    const local = localInput(d)
    expect(local).toBe('2026-11-30T10:00')
    expect(toUtc(local)).toBe(d.toISOString().slice(0, 19))
  })
})
