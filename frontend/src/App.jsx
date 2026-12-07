import { Navigate, Route, Routes, useLocation, Outlet } from 'react-router-dom'
import './App.css'
import AppShell from './components/AppShell.jsx'
import { AuthErrorState, LoadingState } from './components/ProtectedRoute.jsx'
import { useAuth } from './auth/useAuth.js'
import LoginPage from './pages/LoginPage.jsx'
import PasswordChangePage from './pages/PasswordChangePage.jsx'

function ProtectedRoute() {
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

function RequireRole({ role, children }) {
  const { user } = useAuth()
  if (user?.role !== role) {
    return <Navigate to="/app" replace />
  }
  return children
}

function WorkspacePage({ role }) {
  return (
    <section className="workspace-card">
      <p className="eyebrow">{role} workspace</p>
      <h2>{role === 'owner' ? 'Owner workspace' : 'Staff workspace'}</h2>
      <p>StockWise business screens will be added in later milestones.</p>
    </section>
  )
}

function HomePage() {
  const { user } = useAuth()
  return (
    <section className="workspace-card">
      <p className="eyebrow">Signed in as {user.role}</p>
      <h2>Welcome to StockWise</h2>
      <p>Your account is ready. Inventory and sales tools are not part of this milestone.</p>
    </section>
  )
}

function NotFound() {
  return <Navigate to="/" replace />
}

function App() {
  return (
    <Routes>
      <Route path="/" element={<Navigate to="/app" replace />} />
      <Route path="/login" element={<LoginPage />} />
      <Route path="/password-change" element={<PasswordChangePage />} />
      <Route element={<ProtectedRoute />}>
        <Route path="/app" element={<AppShell />}>
          <Route index element={<HomePage />} />
          <Route
            path="owner"
            element={
              <RequireRole role="owner">
                <WorkspacePage role="owner" />
              </RequireRole>
            }
          />
          <Route
            path="staff"
            element={
              <RequireRole role="staff">
                <WorkspacePage role="staff" />
              </RequireRole>
            }
          />
        </Route>
      </Route>
      <Route path="*" element={<NotFound />} />
    </Routes>
  )
}

export default App
