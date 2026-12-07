import { useState } from 'react'
import { Navigate, useNavigate } from 'react-router-dom'
import { ApiError } from '../api/client.js'
import { useAuth } from '../auth/useAuth.js'
import { AuthErrorState, LoadingState } from '../components/ProtectedRoute.jsx'

function passwordErrorMessage(error) {
  if (
    error instanceof ApiError &&
    error.status === 401 &&
    error.detail === 'Current password is incorrect.'
  ) {
    return 'The current password is incorrect. Enter it again and retry.'
  }
  if (error instanceof ApiError && error.status === 422) {
    return error.detail
  }
  if (error instanceof ApiError && error.status >= 500) {
    return 'Password change is temporarily unavailable. Please try again.'
  }
  return error?.detail || 'Password change could not be completed. Please try again.'
}

export default function PasswordChangePage() {
  const auth = useAuth()
  const navigate = useNavigate()
  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [formError, setFormError] = useState('')
  const [submitting, setSubmitting] = useState(false)

  if (auth.status === 'loading') {
    return <LoadingState message="Checking your account..." />
  }
  if (auth.status === 'error') {
    return <AuthErrorState error={auth.error} onRetry={auth.restoreSession} />
  }
  if (auth.status === 'unauthenticated') {
    return <Navigate to="/login" replace />
  }
  if (auth.status === 'password-change-role-unverified') {
    return <Navigate to="/login" replace />
  }
  if (auth.status === 'authenticated') {
    return <Navigate to="/app" replace />
  }
  if (auth.status === 'password-change-unavailable') {
    const isOwner = auth.user?.role === 'owner'
    return (
      <main className="auth-page">
        <section className="auth-card" aria-labelledby="password-change-title">
          <div className="brand-lockup">
            <span className="brand-mark" aria-hidden="true">
              S
            </span>
            <div>
              <p className="brand-name">StockWise</p>
              <p className="brand-caption">Secure account setup</p>
            </div>
          </div>
          <div className="auth-copy">
            <h1 id="password-change-title">
              {isOwner
                ? 'Owner password change unavailable'
                : 'Password change unavailable'}
            </h1>
            <p role="alert">
              {isOwner
                ? 'This password-change endpoint is available only to staff. Your owner account cannot continue until an owner password-change process is provided by the backend.'
                : 'This account cannot use the staff-only password-change endpoint.'}
            </p>
          </div>
          {formError && (
            <p className="message message-error" role="alert">
              {formError}
            </p>
          )}
          <button
            className="secondary-button"
            type="button"
            onClick={handleLogout}
          >
            Sign out
          </button>
        </section>
      </main>
    )
  }
  if (auth.status !== 'password-change-required' || auth.user?.role !== 'staff') {
    return <Navigate to="/app" replace />
  }

  async function handleSubmit(event) {
    event.preventDefault()
    setFormError('')
    if (newPassword !== confirmation) {
      setFormError('New password and confirmation must match.')
      return
    }

    setSubmitting(true)
    try {
      await auth.changePassword({
        current_password: currentPassword,
        new_password: newPassword,
        confirmation,
      })
      navigate('/login', { replace: true })
    } catch (error) {
      setFormError(passwordErrorMessage(error))
    } finally {
      setCurrentPassword('')
      setNewPassword('')
      setConfirmation('')
      setSubmitting(false)
    }
  }

  async function handleLogout() {
    setFormError('')
    try {
      await auth.logout()
      navigate('/login', { replace: true })
    } catch (error) {
      setFormError(passwordErrorMessage(error))
    }
  }

  return (
    <main className="auth-page">
      <section className="auth-card" aria-labelledby="password-change-title">
        <div className="brand-lockup">
          <span className="brand-mark" aria-hidden="true">
            S
          </span>
          <div>
            <p className="brand-name">StockWise</p>
            <p className="brand-caption">Secure account setup</p>
          </div>
        </div>

        <div className="auth-copy">
          <h1 id="password-change-title">Set a new password</h1>
          <p>
            Your account must change its temporary password before you can access
            the workspace.
          </p>
        </div>

        {formError && (
          <p className="message message-error" role="alert">
            {formError}
          </p>
        )}

        <form className="auth-form" onSubmit={handleSubmit}>
          <div className="field">
            <label htmlFor="current-password">Current password</label>
            <input
              id="current-password"
              name="current_password"
              type="password"
              autoComplete="current-password"
              maxLength={128}
              required
              value={currentPassword}
              onChange={(event) => setCurrentPassword(event.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="new-password">New password</label>
            <input
              id="new-password"
              name="new_password"
              type="password"
              autoComplete="new-password"
              minLength={12}
              maxLength={128}
              required
              value={newPassword}
              onChange={(event) => setNewPassword(event.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="password-confirmation">Confirm new password</label>
            <input
              id="password-confirmation"
              name="confirmation"
              type="password"
              autoComplete="new-password"
              minLength={12}
              maxLength={128}
              required
              value={confirmation}
              onChange={(event) => setConfirmation(event.target.value)}
            />
          </div>
          <button className="primary-button" type="submit" disabled={submitting}>
            {submitting ? 'Updating password…' : 'Update password'}
          </button>
        </form>
        <button className="secondary-button sign-out-link" type="button" onClick={handleLogout}>
          Sign out instead
        </button>
      </section>
    </main>
  )
}
