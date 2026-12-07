import { useState } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '../auth/useAuth.js'
import { AuthErrorState, LoadingState } from '../components/ProtectedRoute.jsx'

function loginErrorMessage(error) {
  if (error?.status === 429) {
    return 'Too many sign-in attempts. Please wait before trying again.'
  }
  if (error?.status >= 500) {
    return 'Sign-in is temporarily unavailable. Please try again.'
  }
  return error?.detail || 'Sign-in could not be completed. Please try again.'
}

export default function LoginPage() {
  const auth = useAuth()
  const location = useLocation()
  const navigate = useNavigate()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [formError, setFormError] = useState('')
  const [submitting, setSubmitting] = useState(false)

  if (auth.status === 'loading') {
    return <LoadingState message="Checking your session..." />
  }
  if (auth.status === 'error') {
    return <AuthErrorState error={auth.error} onRetry={auth.restoreSession} />
  }
  if (auth.status === 'authenticated') {
    return <Navigate to="/app" replace />
  }
  if (auth.status === 'password-change-required') {
    return <Navigate to="/password-change" replace />
  }
  if (auth.status === 'password-change-unavailable') {
    return <Navigate to="/password-change" replace />
  }

  async function handleSubmit(event) {
    event.preventDefault()
    setFormError('')
    setSubmitting(true)
    auth.clearNotice()

    try {
      const user = await auth.login({ email, password })
      const requestedPath = location.state?.from?.pathname
      const destination =
        requestedPath?.startsWith('/') &&
        requestedPath !== '/login' &&
        requestedPath !== '/password-change'
          ? requestedPath
          : '/app'
      setPassword('')
      navigate(
        user.must_change_password ? '/password-change' : destination,
        { replace: true },
      )
    } catch (error) {
      setFormError(loginErrorMessage(error))
    } finally {
      setPassword('')
      setSubmitting(false)
    }
  }

  return (
    <main className="auth-page">
      <section className="auth-card" aria-labelledby="login-title">
        <div className="brand-lockup">
          <span className="brand-mark" aria-hidden="true">
            S
          </span>
          <div>
            <p className="brand-name">StockWise</p>
            <p className="brand-caption">Inventory clarity for your business</p>
          </div>
        </div>

        <div className="auth-copy">
          <h1 id="login-title">Welcome back</h1>
          <p>Sign in to continue to your business workspace.</p>
        </div>

        {auth.notice && (
          <p className="message message-info" role="status">
            {auth.notice}
          </p>
        )}
        {formError && (
          <p className="message message-error" role="alert">
            {formError}
          </p>
        )}

        <form className="auth-form" onSubmit={handleSubmit}>
          <div className="field">
            <label htmlFor="login-email">Email address</label>
            <input
              id="login-email"
              name="email"
              type="email"
              autoComplete="username"
              maxLength={320}
              required
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="login-password">Password</label>
            <input
              id="login-password"
              name="password"
              type="password"
              autoComplete="current-password"
              maxLength={1024}
              required
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
          </div>
          <button className="primary-button" type="submit" disabled={submitting}>
            {submitting ? 'Signing in…' : 'Sign in'}
          </button>
        </form>

        <p className="auth-footer">Your session is protected by StockWise.</p>
      </section>
    </main>
  )
}
