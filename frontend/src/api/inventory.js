import { apiRequest } from './client.js'

export const PRODUCT_PAGE_SIZE = 20
export const MOVEMENT_PAGE_SIZE = 20

export const inventoryApi = {
  receiveStock(operation) {
    return apiRequest('/inventory/receive', {
      method: 'POST',
      body: operation,
      uncertainOnFailure: true,
      decimalFields: ['quantity_on_hand', 'quantity', 'quantity_before', 'quantity_after'],
    })
  },

  issueStock(operation) {
    return apiRequest('/inventory/issue', {
      method: 'POST',
      body: operation,
      uncertainOnFailure: true,
      decimalFields: ['quantity_on_hand', 'quantity', 'quantity_before', 'quantity_after'],
    })
  },

  adjustStock(operation) {
    return apiRequest('/inventory/adjustments', {
      method: 'POST',
      body: operation,
      uncertainOnFailure: true,
      decimalFields: ['quantity_on_hand', 'quantity', 'quantity_before', 'quantity_after'],
    })
  },

  createProduct(product) {
    return apiRequest('/products', {
      method: 'POST',
      body: product,
      decimalFields: ['cost_price', 'selling_price'],
    })
  },

  listProducts({ page = 1, page_size = PRODUCT_PAGE_SIZE, is_active, signal } = {}) {
    const query = new URLSearchParams({ page: String(page), page_size: String(page_size) })
    if (is_active !== undefined && is_active !== null) {
      query.set('is_active', String(is_active))
    }
    return apiRequest(`/products?${query.toString()}`, {
      signal,
      decimalFields: ['cost_price', 'selling_price'],
    })
  },

  getProduct(productId, { signal } = {}) {
    return apiRequest(`/products/${encodeURIComponent(productId)}`, {
      signal,
      decimalFields: ['cost_price', 'selling_price'],
    })
  },

  updateProduct(productId, product) {
    return apiRequest(`/products/${encodeURIComponent(productId)}`, {
      method: 'PATCH',
      body: product,
      decimalFields: ['cost_price', 'selling_price'],
    })
  },

  deactivateProduct(productId) {
    return apiRequest(`/products/${encodeURIComponent(productId)}`, {
      method: 'DELETE',
      decimalFields: ['cost_price', 'selling_price'],
    })
  },

  getBalance(productId, { signal } = {}) {
    return apiRequest(`/inventory/${encodeURIComponent(productId)}/balance`, {
      signal,
      decimalFields: ['quantity_on_hand'],
    })
  },

  getProductMovements(productId, { page = 1, page_size = MOVEMENT_PAGE_SIZE, signal } = {}) {
    const query = new URLSearchParams({ page: String(page), page_size: String(page_size) })
    return apiRequest(
      `/inventory/${encodeURIComponent(productId)}/movements?${query.toString()}`,
      {
        signal,
        decimalFields: ['quantity', 'quantity_before', 'quantity_after'],
      },
    )
  },

  listMovements({ page = 1, page_size = MOVEMENT_PAGE_SIZE, signal } = {}) {
    const query = new URLSearchParams({ page: String(page), page_size: String(page_size) })
    return apiRequest(`/inventory/movements?${query.toString()}`, {
      signal,
      decimalFields: ['quantity', 'quantity_before', 'quantity_after'],
    })
  },

  activateProductTracking(productId) {
    return apiRequest(`/products/${encodeURIComponent(productId)}/tracking/activate`, {
      method: 'POST',
      decimalFields: ['cost_price', 'selling_price'],
    })
  },
}
