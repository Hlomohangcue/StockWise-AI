import { useState } from 'react'
import { NavLink, Outlet, useNavigate } from 'react-router-dom'
import { useAuth } from '../auth/useAuth.js'

export default function AppShell() {
  const { user, logout } = useAuth()
  const navigate = useNavigate()
  const [logoutError, setLogoutError] = useState('')

  async function handleLogout() {
    setLogoutError('')
    try {
      await logout()
      navigate('/login', { replace: true })
    } catch {
      setLogoutError('Sign out could not be completed. Please try again.')
    }
  }

  const roleLink =
    user.role === 'owner'
      ? { to: '/app/owner', label: 'Owner workspace' }
      : { to: '/app/staff', label: 'Staff workspace' }

  return (
    <div className="app-layout">
      <header className="app-header">
        <div className="brand-lockup">
          <span className="brand-mark" aria-hidden="true">
            S
          </span>
          <div>
            <p className="brand-name">StockWise</p>
            <p className="brand-caption">Inventory clarity for your business</p>
          </div>
        </div>
        <div className="header-account">
          <div className="account-copy">
            <span className="account-email">{user.email}</span>
            <span className="role-pill">{user.role}</span>
          </div>
          <button className="secondary-button" type="button" onClick={handleLogout}>
            Sign out
          </button>
        </div>
      </header>
      <div className="app-body">
        <nav className="app-nav" aria-label="Main navigation">
          <p className="nav-label">Workspace</p>
          <NavLink to="/app" end>
            Overview
          </NavLink>
          <NavLink to={roleLink.to}>{roleLink.label}</NavLink>
          <NavLink to="/app/inventory">Inventory</NavLink>
          <NavLink to="/app/sales">Sales</NavLink>
        </nav>
        <main className="app-content">
          {logoutError && (
            <p className="message message-error" role="alert">
              {logoutError}
            </p>
          )}
          <Outlet />
        </main>
      </div>
    </div>
  )
}
