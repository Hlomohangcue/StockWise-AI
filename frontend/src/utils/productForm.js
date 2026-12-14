/** Pure helpers for the product create/edit form's threshold handling. */

export const REQUIRED_TEXT = { sku: 100, name: 255, unit: 50 }
export const INTEGER_FIELDS = ['reorder_level', 'safety_stock', 'lead_time_days']
export const PRODUCT_FIELD_LABELS = {
  sku: 'SKU',
  name: 'Name',
  description: 'Description',
  category: 'Category',
  unit: 'Unit',
  cost_price: 'Cost price',
  selling_price: 'Selling price',
  reorder_level: 'Reorder level',
  safety_stock: 'Safety stock',
  lead_time_days: 'Lead time (days)',
}
export const PRODUCT_VALIDATION_FIELDS = Object.fromEntries(
  Object.keys(PRODUCT_FIELD_LABELS).map((field) => [field, field]),
)

// Threshold inputs intentionally start blank: blank means "unconfigured"
// (JSON null) and must never silently mean zero.
export const EMPTY_PRODUCT = {
  sku: '',
  name: '',
  description: '',
  category: '',
  unit: '',
  cost_price: '',
  selling_price: '',
  reorder_level: '',
  safety_stock: '',
  lead_time_days: '',
  is_active: true,
}

/** Render a stored threshold value into the form input text. */
export function thresholdInputValue(value) {
  if (value === null || value === undefined) return ''
  return String(value)
}

/** Convert form text for a threshold field into its JSON payload value. */
export function thresholdPayloadValue(value) {
  const trimmed = String(value ?? '').trim()
  if (trimmed === '') return null
  return Number(trimmed)
}

export function formFromProduct(product) {
  return {
    ...product,
    description: product.description ?? '',
    category: product.category ?? '',
    cost_price: String(product.cost_price),
    selling_price: String(product.selling_price),
    reorder_level: thresholdInputValue(product.reorder_level),
    safety_stock: thresholdInputValue(product.safety_stock),
    lead_time_days: thresholdInputValue(product.lead_time_days),
  }
}

export function toPayload(values) {
  return {
    sku: values.sku.trim(),
    name: values.name.trim(),
    description: values.description.trim() || null,
    category: values.category.trim() || null,
    unit: values.unit.trim(),
    cost_price: values.cost_price.trim(),
    selling_price: values.selling_price.trim(),
    reorder_level: thresholdPayloadValue(values.reorder_level),
    safety_stock: thresholdPayloadValue(values.safety_stock),
    lead_time_days: thresholdPayloadValue(values.lead_time_days),
    is_active: values.is_active,
  }
}

export function validate(values) {
  const errors = {}
  const add = (field, message) => { errors[field] = message }

  for (const [field, max] of Object.entries(REQUIRED_TEXT)) {
    const value = values[field].trim()
    if (!value) add(field, `${PRODUCT_FIELD_LABELS[field]} is required.`)
    else if (value.length > max) add(field, `${PRODUCT_FIELD_LABELS[field]} must be ${max} characters or fewer.`)
  }
  if (values.category.trim().length > 100) {
    add('category', 'Category must be 100 characters or fewer.')
  }

  for (const field of ['cost_price', 'selling_price']) {
    const value = values[field].trim()
    if (!value) {
      add(field, `${PRODUCT_FIELD_LABELS[field]} is required.`)
    } else {
      const amount = /^(?:\d+(?:\.\d{0,2})?|\.\d{1,2})$/.test(value)
      const [whole = '', fraction = ''] = value.split('.')
      const significantDigits = whole.replace(/^0+/, '').length + fraction.length
      if (!amount || significantDigits > 12) {
        add(field, `${PRODUCT_FIELD_LABELS[field]} must be a nonnegative amount with up to 12 digits and 2 decimal places.`)
      }
    }
  }

  for (const field of INTEGER_FIELDS) {
    const value = String(values[field] ?? '').trim()
    // Blank is the unconfigured state (JSON null) and is valid.
    if (value === '') continue
    if (!/^\d+$/.test(value) || !Number.isSafeInteger(Number(value))) {
      add(field, `${PRODUCT_FIELD_LABELS[field]} must be a nonnegative whole number, or blank to leave it unconfigured.`)
    }
  }

  return errors
}

export function changesOnly(original, candidate) {
  const changed = {}
  for (const [key, value] of Object.entries(candidate)) {
    const previous = original[key] ?? (key === 'description' || key === 'category' ? null : original[key])
    if (previous !== value) changed[key] = value
  }
  return changed
}
