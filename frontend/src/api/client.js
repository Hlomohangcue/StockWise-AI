const API_PREFIX = '/api/v1'
export const SESSION_EXPIRED_EVENT = 'stockwise:session-expired'

export class ApiError extends Error {
  constructor(status, detail, kind = 'http') {
    super(detail)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
    this.kind = kind
  }
}

export async function apiRequest(path, { method = 'GET', body, headers = {} } = {}) {
  const requestHeaders = { ...headers }
  const options = {
    method,
    credentials: 'include',
    headers: requestHeaders,
  }

  if (body !== undefined) {
    requestHeaders['Content-Type'] = 'application/json'
    options.body = JSON.stringify(body)
  }

  let response
  try {
    response = await fetch(`${API_PREFIX}${path}`, options)
  } catch (error) {
    if (error instanceof TypeError) {
      throw new ApiError(null, 'Unable to reach StockWise. Check your connection.', 'network')
    }
    throw error
  }

  if (response.status === 204) {
    if (!response.ok) {
      throw new ApiError(response.status, 'The server rejected the request.')
    }
    return null
  }

  const responseText = await response.text()
  let payload = null
  if (responseText) {
    try {
      payload = JSON.parse(responseText)
    } catch {
      throw new ApiError(
        response.status,
        'The server returned an invalid response.',
        'protocol',
      )
    }
  }

  if (!response.ok) {
    if (
      response.status === 401 &&
      !path.startsWith('/auth/') &&
      typeof window !== 'undefined'
    ) {
      window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT))
    }
    const detail =
      typeof payload?.detail === 'string'
        ? payload.detail
        : 'The request could not be completed.'
    const kind = response.status >= 500 ? 'server' : 'http'
    throw new ApiError(response.status, detail, kind)
  }

  return payload
}

export const authApi = {
  login(credentials) {
    return apiRequest('/auth/login', { method: 'POST', body: credentials })
  },
  me() {
    return apiRequest('/auth/me')
  },
  logout() {
    return apiRequest('/auth/logout', { method: 'POST' })
  },
  changePassword(passwords) {
    return apiRequest('/auth/password', { method: 'POST', body: passwords })
  },
}
