import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { useState } from 'react'
import { useAuth } from '../auth/useAuth.js'

export function LoadingState({ message = 'Loading StockWise...' }) {
  return (
    <main className="status-page">
      <section className="status-card" role="status" aria-live="polite">
        <span className="brand-mark" aria-hidden="true">
          S
        </span>
        <h1>{message}</h1>
      </section>
    </main>
  )
}

export function AuthErrorState({ error, onRetry }) {
  const [retrying, setRetrying] = useState(false)
  const forbidden = error?.status === 403
  const serverError = error?.status >= 500
  const title = forbidden
    ? 'Access denied'
    : serverError
      ? 'Service temporarily unavailable'
      : error?.kind === 'network'
        ? 'Unable to connect'
        : 'Authentication unavailable'
  const message = forbidden
    ? 'The server denied access. You are not signed out.'
    : error?.detail || 'StockWise could not verify your session.'

  async function handleRetry() {
    setRetrying(true)
    try {
      await onRetry()
    } finally {
      setRetrying(false)
    }
  }

  return (
    <main className="status-page">
      <section className="status-card" role="alert">
        <h1>{title}</h1>
        <p>{message}</p>
        <button
          className="primary-button"
          type="button"
          onClick={handleRetry}
          disabled={retrying}
        >
          {retrying ? 'Checking…' : 'Try again'}
        </button>
      </section>
    </main>
  )
}

export default function ProtectedRoute() {
  const auth = useAuth()
  const location = useLocation()

  if (auth.status === 'loading') {
    return <LoadingState message="Restoring your session..." />
  }
  if (auth.status === 'error') {
    return <AuthErrorState error={auth.error} onRetry={auth.restoreSession} />
  }
  if (auth.status === 'unauthenticated') {
    return <Navigate to="/login" state={{ from: location }} replace />
  }
  if (
    auth.status === 'password-change-required' ||
    auth.status === 'password-change-unavailable' ||
    auth.status === 'password-change-role-unverified'
  ) {
    return <Navigate to="/password-change" replace />
  }

  return <Outlet />
}

export function RequireRole({ role, children }) {
  const { user } = useAuth()
  if (user?.role !== role) {
    return <Navigate to="/app" replace />
  }
  return children
}
