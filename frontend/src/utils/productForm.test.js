import { describe, expect, it } from 'vitest'
import {
  EMPTY_PRODUCT,
  changesOnly,
  formFromProduct,
  thresholdInputValue,
  thresholdPayloadValue,
  toPayload,
  validate,
} from './productForm.js'

function baseValues(overrides = {}) {
  return {
    ...EMPTY_PRODUCT,
    sku: 'SKU-1',
    name: 'Tea',
    unit: 'kg',
    cost_price: '1.20',
    selling_price: '2.00',
    ...overrides,
  }
}

describe('product threshold tri-state helpers', () => {
  it('keeps blank as the unconfigured default state', () => {
    expect(EMPTY_PRODUCT.reorder_level).toBe('')
    expect(EMPTY_PRODUCT.safety_stock).toBe('')
    expect(EMPTY_PRODUCT.lead_time_days).toBe('')
  })

  it('renders stored null and undefined thresholds blank, never "null"', () => {
    for (const stored of [null, undefined]) {
      expect(thresholdInputValue(stored)).toBe('')
    }
    expect(formFromProduct({
      sku: 'S', name: 'T', unit: 'kg', cost_price: '1.00', selling_price: '2.00',
      reorder_level: null, safety_stock: null, lead_time_days: null,
    }).reorder_level).toBe('')
  })

  it('renders explicit zero and positive stored thresholds verbatim', () => {
    const form = formFromProduct({
      sku: 'S', name: 'T', unit: 'kg', cost_price: '1.00', selling_price: '2.00',
      reorder_level: 0, safety_stock: 3, lead_time_days: 7,
    })
    expect(form.reorder_level).toBe('0')
    expect(form.safety_stock).toBe('3')
    expect(form.lead_time_days).toBe('7')
  })

  it('submits JSON null for blank thresholds and numeric zero for entered zeros', () => {
    expect(thresholdPayloadValue('')).toBeNull()
    expect(thresholdPayloadValue('   ')).toBeNull()
    expect(thresholdPayloadValue('0')).toBe(0)
    expect(thresholdPayloadValue('12')).toBe(12)

    const blank = toPayload(baseValues())
    expect(blank.reorder_level).toBeNull()
    expect(blank.safety_stock).toBeNull()
    expect(blank.lead_time_days).toBeNull()

    const zeros = toPayload(baseValues({ reorder_level: '0', safety_stock: '0', lead_time_days: '0' }))
    expect(zeros.reorder_level).toBe(0)
    expect(zeros.safety_stock).toBe(0)
    expect(zeros.lead_time_days).toBe(0)

    const positive = toPayload(baseValues({ reorder_level: '4', safety_stock: '2', lead_time_days: '9' }))
    expect(positive.reorder_level).toBe(4)
    expect(positive.safety_stock).toBe(2)
    expect(positive.lead_time_days).toBe(9)
  })

  it('accepts blank thresholds while still rejecting invalid entries', () => {
    expect(Object.keys(validate(baseValues()))).toEqual([])

    const invalid = validate(baseValues({ reorder_level: '-1', safety_stock: 'abc', lead_time_days: '1.5' }))
    expect(invalid.reorder_level).toMatch(/nonnegative whole number/)
    expect(invalid.safety_stock).toMatch(/nonnegative whole number/)
    expect(invalid.lead_time_days).toMatch(/nonnegative whole number/)
  })

  it('keeps an unrelated edit from converting unconfigured thresholds into zeros', () => {
    const original = toPayload(formFromProduct({
      sku: 'SKU-5', name: 'Tea', description: null, category: null, unit: 'kg',
      cost_price: '1.00', selling_price: '2.00',
      reorder_level: null, safety_stock: null, lead_time_days: null, is_active: true,
    }))
    const candidate = toPayload(baseValues({
      sku: 'SKU-5', name: 'Green tea', cost_price: '1.00', selling_price: '2.00',
    }))
    expect(changesOnly(original, candidate)).toEqual({ name: 'Green tea' })
  })

  it('reports a real change when a threshold moves between null and a value', () => {
    const original = toPayload(baseValues())
    const candidate = toPayload(baseValues({ reorder_level: '0' }))
    expect(changesOnly(original, candidate)).toEqual({ reorder_level: 0 })
  })
})
