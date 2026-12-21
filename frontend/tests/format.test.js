import { afterEach, describe, expect, it, vi } from 'vitest'
import { fmt, lastMonth, thisMonth } from '../src/api'

describe('fmt.money', () => {
  it('formats whole pounds by default', () => {
    expect(fmt.money(28500)).toBe('£28,500')
  })
  it('uses the amount currency', () => {
    expect(fmt.money(1234.4, 'USD')).toBe('US$1,234')
    expect(fmt.money(-50, 'EUR')).toBe('-€50')
  })
  it('shows a dash when there is no amount', () => {
    for (const v of [null, undefined, '']) expect(fmt.money(v)).toBe('—')
  })
  it('falls back to code and number for an unknown currency', () => {
    expect(fmt.money(1000, 'NOT-A-CURRENCY')).toMatch(/^NOT-A-CURRENCY 1[,.]?000$/)
  })
  it('keeps zero as a figure, not a dash', () => {
    expect(fmt.money(0)).toBe('£0')
  })
})

describe('fmt.num and fmt.pct', () => {
  it('rounds to the given decimals', () => {
    expect(fmt.num(1234.567)).toBe('1,234.6')
    expect(fmt.num(1234.567, 2)).toBe('1,234.57')
    expect(fmt.num(null)).toBe('—')
  })
  it('shows one decimal place for percentages', () => {
    expect(fmt.pct(12.345)).toBe('12.3%')
    expect(fmt.pct(0)).toBe('0.0%')
    expect(fmt.pct(undefined)).toBe('—')
  })
})

describe('fmt.date and fmt.month', () => {
  it('formats ISO dates the UK way', () => {
    expect(fmt.date('2026-11-30T12:00:00Z')).toBe('30 Nov 2026')
    expect(fmt.date(null)).toBe('—')
  })
  it('formats a YYYY-MM month', () => {
    expect(fmt.month('2026-11')).toBe('Nov 26')
    expect(fmt.month('')).toBe('—')
  })
})

describe('thisMonth and lastMonth', () => {
  afterEach(() => vi.useRealTimers())

  it('give YYYY-MM for now and the month before', () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-12-15T12:00:00Z'))
    expect(thisMonth()).toBe('2026-12')
    expect(lastMonth()).toBe('2026-11')
  })
  it('lastMonth crosses the year end', () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2027-01-20T12:00:00Z'))
    expect(lastMonth()).toBe('2026-12')
  })
})
