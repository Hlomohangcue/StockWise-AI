/** Presentation helpers shared by the reorder and dashboard workflows. */

export const REASON_LABELS = {
  out_of_stock: 'Out of stock',
  low_stock: 'Low stock',
  healthy: 'Healthy stock',
  product_inactive: 'Inactive product — diagnostic only',
  tracking_not_activated: 'Tracking has not been activated',
  insufficient_history: 'Insufficient tracking history (14 days required)',
  missing_configuration: 'Reorder configuration incomplete (lead time or safety stock missing)',
  no_recorded_demand: 'No recorded sales in the tracking window',
  negative_inventory_integrity_error: 'Inventory integrity error — stock record is invalid',
}

export function reasonLabel(reason) {
  if (reason === null || reason === undefined || reason === '') return 'Not available'
  return REASON_LABELS[reason] || 'Status unavailable'
}

/** Render a backend timestamp (naive or offset UTC) for non-technical readers. */
export function formatUtcTimestamp(value) {
  if (typeof value !== 'string' || !value.trim()) return '—'
  const normalized = value.trim().endsWith('Z') || /[+-]\d{2}:\d{2}$/.test(value.trim())
    ? value.trim()
    : `${value.trim()}Z`
  const date = new Date(normalized)
  if (!Number.isFinite(date.getTime())) return '—'
  return `${date.toISOString().slice(0, 19).replace('T', ' ')} UTC`
}

/** Render a backend decimal string or null without any numeric coercion. */
export function formatQuantity(value) {
  if (value === null || value === undefined || value === '') return '—'
  return String(value)
}

/** Render an integer-or-null field, distinguishing zero from unconfigured. */
export function formatThreshold(value) {
  if (value === null || value === undefined) return 'Not configured'
  return String(value)
}

/** Add two nonnegative decimal strings exactly at thousandths scale. */
export function addDecimalQuantity(total, value) {
  const parse = (input) => {
    const text = String(input ?? '0').trim() || '0'
    const match = /^(\d+)(?:\.(\d{1,3})?)?$/.exec(text)
    if (!match) return null
    const whole = match[1]
    const fraction = (match[2] || '').padEnd(3, '0').slice(0, 3)
    return BigInt(`${whole}${fraction}`)
  }
  const left = parse(total)
  const right = parse(value)
  if (left === null || right === null) return total
  const summed = left + right
  const whole = summed / 1000n
  const fraction = (summed % 1000n).toString().padStart(3, '0')
  return `${whole}.${fraction}`
}
