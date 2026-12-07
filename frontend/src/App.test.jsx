import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import App from './App.jsx'
import { AuthProvider } from './auth/AuthProvider.jsx'
import { useAuth } from './auth/useAuth.js'
import { ApiError, authApi, SESSION_EXPIRED_EVENT } from './api/client.js'

vi.mock('./api/client.js', () => {
  class MockApiError extends Error {
    constructor(status, detail, kind = 'http') {
      super(detail)
      this.name = 'ApiError'
      this.status = status
      this.detail = detail
      this.kind = kind
    }
  }

  return {
    ApiError: MockApiError,
    SESSION_EXPIRED_EVENT: 'stockwise:session-expired',
    authApi: {
      login: vi.fn(),
      me: vi.fn(),
      logout: vi.fn(),
      changePassword: vi.fn(),
    },
  }
})

function SessionRefreshButton() {
  const { restoreSession } = useAuth()
  return (
    <button type="button" onClick={restoreSession}>
      Recheck session
    </button>
  )
}

function SessionExpiryButton() {
  return (
    <button
      type="button"
      onClick={() => window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT))}
    >
      Expire session
    </button>
  )
}

function renderApp(path = '/') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <App />
        <SessionRefreshButton />
        <SessionExpiryButton />
      </AuthProvider>
    </MemoryRouter>,
  )
}

function identity(role = 'owner', mustChangePassword = false) {
  return {
    user_id: role === 'owner' ? 1 : 2,
    email: `${role}@example.com`,
    role,
    must_change_password: mustChangePassword,
  }
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

beforeEach(() => {
  vi.clearAllMocks()
  authApi.me.mockRejectedValue(new ApiError(401, 'Authentication is required.'))
})

describe('StockWise authentication and access control', () => {
  it('signs in an owner and does not persist credentials or session tokens', async () => {
    const user = userEvent.setup()
    const storageWrite = vi.spyOn(Storage.prototype, 'setItem')
    authApi.login.mockResolvedValue(identity('owner'))
    renderApp('/login')

    await user.type(await screen.findByLabelText('Email address'), 'owner@example.com')
    await user.type(await screen.findByLabelText('Password'), 'owner password')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(await screen.findByRole('heading', { name: 'Welcome to StockWise' })).not.toBeNull()
    expect(authApi.login).toHaveBeenCalledWith({
      email: 'owner@example.com',
      password: 'owner password',
    })
    expect(storageWrite).not.toHaveBeenCalled()
    expect(localStorage.length).toBe(0)
    expect(sessionStorage.length).toBe(0)
  })

  it('shows the backend login error without authenticating', async () => {
    const user = userEvent.setup()
    authApi.login.mockRejectedValue(
      new ApiError(401, 'Email or password is incorrect.'),
    )
    renderApp('/login')

    await user.type(await screen.findByLabelText('Email address'), 'owner@example.com')
    await user.type(await screen.findByLabelText('Password'), 'wrong password')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(await screen.findByRole('alert')).toHaveProperty(
      'textContent',
      'Email or password is incorrect.',
    )
    expect(screen.queryByRole('navigation')).toBeNull()
  })

  it.each([
    ['owner', 'Owner workspace', 'Staff workspace'],
    ['staff', 'Staff workspace', 'Owner workspace'],
  ])('restores a %s session with only its role navigation', async (role, visible, hidden) => {
    authApi.me.mockResolvedValue(identity(role))
    renderApp('/app')

    expect(await screen.findByRole('link', { name: visible })).not.toBeNull()
    expect(screen.queryByRole('link', { name: hidden })).toBeNull()
    expect(screen.getByText(`${role}@example.com`)).not.toBeNull()
  })

  it('redirects protected routes to login when the session is missing', async () => {
    renderApp('/app/owner')

    expect(await screen.findByRole('heading', { name: 'Welcome back' })).not.toBeNull()
    expect(screen.queryByRole('navigation')).toBeNull()
  })

  it('prevents staff from opening the owner workspace directly', async () => {
    authApi.me.mockResolvedValue(identity('staff'))
    renderApp('/app/owner')

    expect(await screen.findByRole('heading', { name: 'Welcome to StockWise' })).not.toBeNull()
    expect(screen.queryByRole('link', { name: 'Owner workspace' })).toBeNull()
  })

  it('clears authentication after logout', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    authApi.logout.mockResolvedValue(null)
    renderApp('/app')

    await user.click(await screen.findByRole('button', { name: 'Sign out' }))

    expect(await screen.findByRole('heading', { name: 'Welcome back' })).not.toBeNull()
    expect(screen.getByText('You have been signed out.')).not.toBeNull()
  })

  it('treats a 401 after an authenticated session as expiry', async () => {
    const user = userEvent.setup()
    authApi.me
      .mockResolvedValueOnce(identity('owner'))
      .mockRejectedValueOnce(new ApiError(401, 'Authentication is required.'))
    renderApp('/app')

    await user.click(await screen.findByRole('button', { name: 'Recheck session' }))

    expect(
      await screen.findByText('Your session has expired. Please sign in again.'),
    ).not.toBeNull()
    expect(screen.getByRole('heading', { name: 'Welcome back' })).not.toBeNull()
  })

  it('clears protected access when the API client reports session expiry', async () => {
    const user = userEvent.setup()
    authApi.me.mockResolvedValue(identity('owner'))
    renderApp('/app')

    await user.click(await screen.findByRole('button', { name: 'Expire session' }))

    expect(
      await screen.findByText('Your session has expired. Please sign in again.'),
    ).not.toBeNull()
    expect(screen.getByRole('heading', { name: 'Welcome back' })).not.toBeNull()
  })

  it('shows network failures distinctly and allows session restoration retry', async () => {
    const user = userEvent.setup()
    authApi.me
      .mockRejectedValueOnce(
        new ApiError(null, 'Unable to reach StockWise. Check your connection.', 'network'),
      )
      .mockResolvedValueOnce(identity('staff'))
    renderApp('/app')

    expect(await screen.findByRole('heading', { name: 'Unable to connect' })).not.toBeNull()
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('link', { name: 'Staff workspace' })).not.toBeNull()
  })

  it('does not interpret an unrelated 403 as an expired session', async () => {
    authApi.me.mockRejectedValue(
      new ApiError(403, 'Owner access is required.'),
    )
    renderApp('/app')

    expect(await screen.findByRole('heading', { name: 'Access denied' })).not.toBeNull()
    expect(screen.queryByRole('heading', { name: 'Welcome back' })).toBeNull()
  })

  it('restores a temporary-password session and submits the verified password contract', async () => {
    const user = userEvent.setup()
    authApi.login.mockResolvedValue(identity('staff', true))
    authApi.changePassword.mockResolvedValue(null)
    renderApp('/login')

    await user.type(await screen.findByLabelText('Email address'), 'staff@example.com')
    await user.type(await screen.findByLabelText('Password'), 'temporary password')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(await screen.findByRole('heading', { name: 'Set a new password' })).not.toBeNull()
    await user.type(screen.getByLabelText('Current password'), 'temporary password')
    await user.type(screen.getByLabelText('New password'), 'new secure password')
    await user.type(screen.getByLabelText('Confirm new password'), 'new secure password')
    await user.click(screen.getByRole('button', { name: 'Update password' }))

    expect(authApi.changePassword).toHaveBeenCalledWith({
      current_password: 'temporary password',
      new_password: 'new secure password',
      confirmation: 'new secure password',
    })
    expect(await screen.findByText('Password updated. Sign in with your new password.')).not.toBeNull()
    expect(screen.getByRole('heading', { name: 'Welcome back' })).not.toBeNull()
  })

  it('requires role verification after a temporary-password 403 before showing the staff flow', async () => {
    const user = userEvent.setup()
    authApi.me.mockRejectedValue(
      new ApiError(
        403,
        'Password change required before normal application access.',
      ),
    )
    authApi.login.mockResolvedValue(identity('staff', true))
    renderApp('/app')

    expect(await screen.findByRole('heading', { name: 'Welcome back' })).not.toBeNull()
    expect(
      screen.getByText(
        'Sign in again to verify your account before changing a temporary password.',
      ),
    ).not.toBeNull()
    expect(screen.queryByLabelText('New password')).toBeNull()
    expect(authApi.changePassword).not.toHaveBeenCalled()

    await user.type(screen.getByLabelText('Email address'), 'staff@example.com')
    await user.type(screen.getByLabelText('Password'), 'temporary password')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(
      await screen.findByRole('heading', { name: 'Set a new password' }),
    ).not.toBeNull()
    expect(screen.getByLabelText('Current password')).not.toBeNull()
  })

  it('blocks an owner temporary-password state without calling the staff endpoint', async () => {
    const user = userEvent.setup()
    authApi.login.mockResolvedValue(identity('owner', true))
    renderApp('/login')

    await user.type(await screen.findByLabelText('Email address'), 'owner@example.com')
    await user.type(screen.getByLabelText('Password'), 'owner password')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(
      await screen.findByRole('heading', {
        name: 'Owner password change unavailable',
      }),
    ).not.toBeNull()
    expect(screen.queryByLabelText('Current password')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Update password' })).toBeNull()
    expect(authApi.changePassword).not.toHaveBeenCalled()
  })

  it('keeps the password form for a wrong current password', async () => {
    const user = userEvent.setup()
    authApi.login.mockResolvedValue(identity('staff', true))
    authApi.changePassword.mockRejectedValue(
      new ApiError(401, 'Current password is incorrect.'),
    )
    renderApp('/login')

    await user.type(await screen.findByLabelText('Email address'), 'staff@example.com')
    await user.type(await screen.findByLabelText('Password'), 'temporary password')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    await screen.findByRole('heading', { name: 'Set a new password' })
    await user.type(screen.getByLabelText('Current password'), 'wrong current')
    await user.type(screen.getByLabelText('New password'), 'new secure password')
    await user.type(screen.getByLabelText('Confirm new password'), 'new secure password')
    await user.click(screen.getByRole('button', { name: 'Update password' }))

    expect(await screen.findByRole('alert')).toHaveProperty(
      'textContent',
      'The current password is incorrect. Enter it again and retry.',
    )
    expect(screen.getByRole('heading', { name: 'Set a new password' })).not.toBeNull()
  })

  it('treats a password-change 401 for a missing session as session expiry', async () => {
    const user = userEvent.setup()
    authApi.login.mockResolvedValue(identity('staff', true))
    authApi.changePassword.mockRejectedValue(
      new ApiError(401, 'Authentication is required.'),
    )
    renderApp('/login')

    await user.type(await screen.findByLabelText('Email address'), 'staff@example.com')
    await user.type(await screen.findByLabelText('Password'), 'temporary password')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    await screen.findByRole('heading', { name: 'Set a new password' })
    await user.type(screen.getByLabelText('Current password'), 'temporary password')
    await user.type(screen.getByLabelText('New password'), 'new secure password')
    await user.type(screen.getByLabelText('Confirm new password'), 'new secure password')
    await user.click(screen.getByRole('button', { name: 'Update password' }))

    expect(
      await screen.findByText('Your session has expired. Please sign in again.'),
    ).not.toBeNull()
    expect(screen.getByRole('heading', { name: 'Welcome back' })).not.toBeNull()
  })
})
