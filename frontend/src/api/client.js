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

function preserveDecimalFields(jsonText, fieldNames) {
  const fields = new Set(fieldNames)
  let result = ''
  let index = 0

  while (index < jsonText.length) {
    if (jsonText[index] !== '"') {
      result += jsonText[index]
      index += 1
      continue
    }

    const keyStart = index
    index += 1
    while (index < jsonText.length) {
      if (jsonText[index] === '\\') {
        index += 2
      } else if (jsonText[index] === '"') {
        index += 1
        break
      } else {
        index += 1
      }
    }

    const rawKey = jsonText.slice(keyStart, index)
    result += rawKey
    let colon = index
    while (/\s/.test(jsonText[colon] || '')) colon += 1
    if (jsonText[colon] !== ':' || !fields.has(JSON.parse(rawKey))) continue

    result += jsonText.slice(index, colon + 1)
    index = colon + 1
    while (/\s/.test(jsonText[index] || '')) {
      result += jsonText[index]
      index += 1
    }

    const numericValue = jsonText.slice(index).match(/^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?/)
    if (numericValue) {
      result += JSON.stringify(numericValue[0])
      index += numericValue[0].length
    }
  }

  return result
}

export async function apiRequest(
  path,
  {
    method = 'GET', body, headers = {}, signal, decimalFields = [],
    uncertainOnFailure = false,
  } = {},
) {
  const uncertainStockMutation = uncertainOnFailure && method.toUpperCase() === 'POST'
  const requestHeaders = { ...headers }
  const options = {
    method,
    credentials: 'include',
    headers: requestHeaders,
    signal,
  }

  if (body !== undefined) {
    requestHeaders['Content-Type'] = 'application/json'
    options.body = JSON.stringify(body)
  }

  let response
  try {
    response = await fetch(`${API_PREFIX}${path}`, options)
  } catch (error) {
    if (error?.name === 'AbortError') throw error
    throw new ApiError(
      null,
      uncertainStockMutation
        ? 'StockWise could not be reached; the operation outcome is uncertain.'
        : 'Unable to reach StockWise. Check your connection.',
      uncertainStockMutation ? 'uncertain' : 'network',
    )
  }

  if (response.status === 204) {
    if (!response.ok) {
      throw new ApiError(response.status, 'The server rejected the request.')
    }
    if (uncertainStockMutation) {
      throw new ApiError(
        response.status,
        'The server accepted the operation, but its result could not be confirmed.',
        'uncertain',
      )
    }
    return null
  }

  let responseText
  try {
    responseText = await response.text()
  } catch {
    if (!response.ok && response.status === 401 && !path.startsWith('/auth/') && typeof window !== 'undefined') {
      window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT))
    }
    throw new ApiError(
      response.status,
      response.ok
        ? 'The server accepted the request, but its response could not be read.'
        : 'The server response could not be read.',
      uncertainStockMutation && response.ok ? 'uncertain' : 'network',
    )
  }

  if (!responseText && response.ok && uncertainStockMutation) {
    throw new ApiError(
      response.status,
      'The server accepted the operation, but its result could not be confirmed.',
      'uncertain',
    )
  }
  let payload = null
  if (responseText) {
    try {
      const jsonText = decimalFields.length
        ? preserveDecimalFields(responseText, decimalFields)
        : responseText
      payload = JSON.parse(jsonText)
    } catch {
      if (uncertainStockMutation && response.ok) {
        throw new ApiError(
          response.status,
          'The server accepted the operation, but its response could not be confirmed.',
          'uncertain',
        )
      }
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
    const detail = typeof payload?.detail === 'string'
      ? payload.detail
      : Array.isArray(payload?.detail)
        ? payload.detail.map((issue) => {
          const location = Array.isArray(issue.loc)
            ? issue.loc.filter((part) => part !== 'body').join('.')
            : ''
          return location ? `${location}: ${issue.msg}` : issue.msg
        }).filter(Boolean).join(' ')
        : 'The request could not be completed.'
    const kind = response.status >= 500 ? 'server' : 'http'
    throw new ApiError(response.status, detail, kind)
  }

  if (uncertainStockMutation && payload === null) {
    throw new ApiError(
      response.status,
      'The server accepted the operation, but its result could not be confirmed.',
      'uncertain',
    )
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
