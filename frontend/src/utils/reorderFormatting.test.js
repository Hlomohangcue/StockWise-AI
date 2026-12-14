import { describe, expect, it } from 'vitest'
import {
  addDecimalQuantity,
  formatQuantity,
  formatThreshold,
  formatUtcTimestamp,
  reasonLabel,
} from './reorderFormatting.js'

describe('reorder formatting helpers', () => {
  it('maps backend reason codes to stable human-readable labels', () => {
    expect(reasonLabel('out_of_stock')).toBe('Out of stock')
    expect(reasonLabel('low_stock')).toBe('Low stock')
    expect(reasonLabel('healthy')).toBe('Healthy stock')
    expect(reasonLabel('tracking_not_activated')).toMatch(/Tracking has not been activated/)
    expect(reasonLabel('insufficient_history')).toMatch(/14 days/)
    expect(reasonLabel('missing_configuration')).toMatch(/lead time or safety stock/)
    expect(reasonLabel('no_recorded_demand')).toMatch(/No recorded sales/)
    expect(reasonLabel('product_inactive')).toMatch(/Inactive product/)
    expect(reasonLabel('negative_inventory_integrity_error')).toMatch(/integrity/i)
    expect(reasonLabel(null)).toBe('Not available')
    expect(reasonLabel('unknown_code')).toBe('Status unavailable')
  })

  it('formats timestamps and thresholds without fabricating values', () => {
    expect(formatUtcTimestamp('2026-12-11T14:01:59')).toBe('2026-12-11 14:01:59 UTC')
    expect(formatUtcTimestamp('2026-12-11T14:01:59Z')).toBe('2026-12-11 14:01:59 UTC')
    expect(formatUtcTimestamp('not-a-date')).toBe('—')
    expect(formatUtcTimestamp(null)).toBe('—')

    expect(formatQuantity(null)).toBe('—')
    expect(formatQuantity('37.000')).toBe('37.000')

    expect(formatThreshold(null)).toBe('Not configured')
    expect(formatThreshold(0)).toBe('0')
    expect(formatThreshold(7)).toBe('7')
  })

  it('adds decimal quantity strings exactly at thousandths scale', () => {
    expect(addDecimalQuantity('0', '10.000')).toBe('10.000')
    expect(addDecimalQuantity('10.000', '2')).toBe('12.000')
    expect(addDecimalQuantity('0.125', '0.875')).toBe('1.000')
    expect(addDecimalQuantity('0.1', '0.2')).toBe('0.300')
    // Malformed input never corrupts the running total.
    expect(addDecimalQuantity('5.000', 'nonsense')).toBe('5.000')
  })
})
