import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import { authApi, SESSION_EXPIRED_EVENT } from '../api/client.js'
import { AuthContext } from './AuthContext.js'
import { PASSWORD_CHANGE_REQUIRED_DETAIL } from './constants.js'

const SESSION_EXPIRED_NOTICE = 'Your session has expired. Please sign in again.'
const ROLE_VERIFICATION_NOTICE =
  'Sign in again to verify your account before changing a temporary password.'

function authenticatedState(user) {
  let status = 'authenticated'
  if (user.must_change_password) {
    status =
      user.role === 'staff'
        ? 'password-change-required'
        : 'password-change-unavailable'
  }
  return {
    status,
    user,
    error: null,
    notice: null,
  }
}

function failedSessionState(error, hadSession) {
  if (error?.status === 401) {
    return {
      status: 'unauthenticated',
      user: null,
      error: null,
      notice: hadSession ? SESSION_EXPIRED_NOTICE : null,
    }
  }
  if (
    error?.status === 403 &&
    error.detail === PASSWORD_CHANGE_REQUIRED_DETAIL
  ) {
    return {
      status: 'password-change-role-unverified',
      user: null,
      error: null,
      notice: ROLE_VERIFICATION_NOTICE,
    }
  }
  return {
    status: 'error',
    user: null,
    error,
    notice: null,
  }
}

export function AuthProvider({ children }) {
  const [auth, setAuthState] = useState({
    status: 'loading',
    user: null,
    error: null,
    notice: null,
  })
  const authRef = useRef(auth)

  const updateAuth = useCallback((next) => {
    authRef.current = next
    setAuthState(next)
  }, [])

  const restoreSession = useCallback(async () => {
    const previousStatus = authRef.current.status
    const hadSession =
      previousStatus === 'authenticated' ||
      previousStatus === 'password-change-required'

    try {
      const user = await authApi.me()
      updateAuth(authenticatedState(user))
      return user
    } catch (error) {
      updateAuth(failedSessionState(error, hadSession))
      return null
    }
  }, [updateAuth])

  useEffect(() => {
    let active = true
    authApi
      .me()
      .then((user) => {
        if (active) {
          updateAuth(authenticatedState(user))
        }
      })
      .catch((error) => {
        if (active) {
          updateAuth(failedSessionState(error, false))
        }
      })
    return () => {
      active = false
    }
  }, [updateAuth])

  useEffect(() => {
    function handleSessionExpired() {
      const current = authRef.current
      if (
        current.status === 'authenticated' ||
        current.status === 'password-change-required' ||
        current.status === 'password-change-unavailable'
      ) {
        updateAuth({
          status: 'unauthenticated',
          user: null,
          error: null,
          notice: SESSION_EXPIRED_NOTICE,
        })
      }
    }

    window.addEventListener(SESSION_EXPIRED_EVENT, handleSessionExpired)
    return () => {
      window.removeEventListener(SESSION_EXPIRED_EVENT, handleSessionExpired)
    }
  }, [updateAuth])

  const login = useCallback(
    async (credentials) => {
      const user = await authApi.login(credentials)
      updateAuth(authenticatedState(user))
      return user
    },
    [updateAuth],
  )

  const logout = useCallback(async () => {
    await authApi.logout()
    updateAuth({
      status: 'unauthenticated',
      user: null,
      error: null,
      notice: 'You have been signed out.',
    })
  }, [updateAuth])

  const changePassword = useCallback(
    async (passwords) => {
      const current = authRef.current
      if (
        current.status !== 'password-change-required' ||
        current.user?.role !== 'staff'
      ) {
        throw new Error('Password changes are only available for temporary staff accounts.')
      }
      try {
        await authApi.changePassword(passwords)
        updateAuth({
          status: 'unauthenticated',
          user: null,
          error: null,
          notice: 'Password updated. Sign in with your new password.',
        })
      } catch (error) {
        if (
          error?.status === 401 &&
          error.detail === 'Authentication is required.'
        ) {
          updateAuth({
            status: 'unauthenticated',
            user: null,
            error: null,
            notice: SESSION_EXPIRED_NOTICE,
          })
        }
        throw error
      }
    },
    [updateAuth],
  )

  const clearNotice = useCallback(() => {
    const current = authRef.current
    if (current.notice) {
      updateAuth({ ...current, notice: null })
    }
  }, [updateAuth])

  const value = useMemo(
    () => ({
      ...auth,
      login,
      logout,
      changePassword,
      restoreSession,
      clearNotice,
    }),
    [auth, login, logout, changePassword, restoreSession, clearNotice],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
