import { ApiError, apiRequest } from './client.js'

export const REORDER_PAGE_SIZE = 20

// Decimal fields are transported as JSON numbers by the backend and preserved
// as exact decimal strings by the shared client before reaching callers.
const REORDER_DECIMAL_FIELDS = [
  'elapsed_tracking_days',
  'total_sold_in_window',
  'average_daily_demand',
  'calculated_reorder_point',
  'effective_reorder_point',
  'on_hand',
  'target_stock_level',
  'suggested_quantity',
]

const REASON_CODES = new Set([
  'out_of_stock',
  'low_stock',
  'healthy',
  'product_inactive',
  'tracking_not_activated',
  'insufficient_history',
  'missing_configuration',
  'no_recorded_demand',
  'negative_inventory_integrity_error',
])

function isRecord(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

function isSafeIntegerAtLeast(value, minimum) {
  return Number.isSafeInteger(value) && value >= minimum
}

function isDecimalString(value, { maxFractionDigits = 6 } = {}) {
  if (typeof value !== 'string' || !/^\d+(?:\.\d+)?$/.test(value)) return false
  const fraction = value.split('.')[1] || ''
  return fraction.length <= maxFractionDigits
}

function isNullableDecimalString(value) {
  return value === null || isDecimalString(value)
}

function isNullableInteger(value) {
  return value === null || isSafeIntegerAtLeast(value, 0)
}

function isNullableTimestamp(value) {
  if (value === null) return true
  return typeof value === 'string'
    && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?$/.test(value)
}

function isReason(value) {
  return value === null || (typeof value === 'string' && REASON_CODES.has(value))
}

export function isReorderRecommendation(value) {
  return isRecord(value)
    && isSafeIntegerAtLeast(value.product_id, 1)
    && typeof value.sku === 'string' && value.sku.trim().length > 0
    && typeof value.name === 'string' && value.name.trim().length > 0
    && typeof value.unit === 'string' && value.unit.trim().length > 0
    && typeof value.is_active === 'boolean'
    && isNullableTimestamp(value.tracking_started_at)
    && isNullableTimestamp(value.as_of)
    && isNullableTimestamp(value.window_start)
    && isNullableTimestamp(value.window_end)
    && isNullableDecimalString(value.elapsed_tracking_days)
    && isNullableDecimalString(value.total_sold_in_window)
    && isNullableDecimalString(value.average_daily_demand)
    && isNullableInteger(value.lead_time_days)
    && isNullableInteger(value.safety_stock)
    && isNullableInteger(value.configured_reorder_level)
    && isNullableDecimalString(value.calculated_reorder_point)
    && isNullableDecimalString(value.effective_reorder_point)
    && isDecimalString(value.on_hand)
    && isNullableDecimalString(value.target_stock_level)
    && isNullableDecimalString(value.suggested_quantity)
    && typeof value.actionable === 'boolean'
    && isReason(value.reason)
}

function requireRecommendation(value) {
  if (!isReorderRecommendation(value)) {
    throw new ApiError(null, 'The server returned an invalid reorder recommendation.', 'protocol')
  }
  return value
}

function isReorderPage(value, requestedPage, requestedPageSize) {
  if (
    !isRecord(value)
    || !Array.isArray(value.items)
    || !isSafeIntegerAtLeast(value.total, 0)
    || !isSafeIntegerAtLeast(value.page, 1)
    || value.page !== requestedPage
    || !isSafeIntegerAtLeast(value.page_size, 1)
    || value.page_size !== requestedPageSize
    || !isSafeIntegerAtLeast(value.total_pages, 0)
    || typeof value.has_next !== 'boolean'
    || typeof value.has_previous !== 'boolean'
    || !isNullableTimestamp(value.as_of)
  ) {
    return false
  }

  const expectedTotalPages = value.total === 0 ? 0 : Math.ceil(value.total / value.page_size)
  const expectedItemCount = Math.min(
    value.page_size,
    Math.max(0, value.total - (value.page - 1) * value.page_size),
  )
  return value.total_pages === expectedTotalPages
    && value.items.length === expectedItemCount
    && value.items.every(isReorderRecommendation)
    && value.has_next === (value.page < value.total_pages)
    && value.has_previous === (value.page > 1 && value.total_pages > 0)
}

export const reorderApi = {
  async listReorderRecommendations({
    page = 1,
    page_size = REORDER_PAGE_SIZE,
    signal,
  } = {}) {
    const query = new URLSearchParams({ page: String(page), page_size: String(page_size) })
    const result = await apiRequest(`/reorder-recommendations?${query.toString()}`, {
      signal,
      decimalFields: REORDER_DECIMAL_FIELDS,
    })
    if (!isReorderPage(result, page, page_size)) {
      throw new ApiError(null, 'The server returned an invalid reorder recommendations page.', 'protocol')
    }
    return result
  },

  async getReorderRecommendation(productId, { signal } = {}) {
    if (!Number.isSafeInteger(Number(productId)) || Number(productId) < 1) {
      throw new TypeError('Product ID must be a positive integer.')
    }
    const result = await apiRequest(
      `/reorder-recommendations/${encodeURIComponent(productId)}`,
      { signal, decimalFields: REORDER_DECIMAL_FIELDS },
    )
    return requireRecommendation(result)
  },
}
