import { Navigate, Route, Routes, useLocation, Outlet, useParams } from 'react-router-dom'
import './App.css'
import AppShell from './components/AppShell.jsx'
import { AuthErrorState, LoadingState } from './components/ProtectedRoute.jsx'
import { useAuth } from './auth/useAuth.js'
import LoginPage from './pages/LoginPage.jsx'
import PasswordChangePage from './pages/PasswordChangePage.jsx'
import InventoryPage from './pages/InventoryPage.jsx'
import ProductDetailsPage from './pages/ProductDetailsPage.jsx'
import ProductFormPage from './pages/ProductFormPage.jsx'
import { UncertainStockOperationProvider } from './components/UncertainStockOperationProvider.jsx'
import { SalesSubmissionProvider } from './components/SalesSubmissionProvider.jsx'
import SalesPage from './pages/SalesPage.jsx'
import SaleDetailsPage from './pages/SaleDetailsPage.jsx'
import SaleCreatePage from './pages/SaleCreatePage.jsx'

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
      <p>Your account is ready. Browse products and current stock from Inventory.</p>
    </section>
  )
}

function NotFound() {
  return <Navigate to="/" replace />
}

function ProductDetailsRoute() {
  const { productId } = useParams()
  return <ProductDetailsPage key={productId} productId={productId} />
}

function ProductFormRoute() {
  const { productId } = useParams()
  return <ProductFormPage key={productId} productId={productId} />
}

function App() {
  return (
    <UncertainStockOperationProvider>
      <Routes>
        <Route path="/" element={<Navigate to="/app" replace />} />
        <Route path="/login" element={<LoginPage />} />
        <Route path="/password-change" element={<PasswordChangePage />} />
        <Route element={<ProtectedRoute />}>
          <Route path="/app" element={<SalesSubmissionProvider><AppShell /></SalesSubmissionProvider>}>
            <Route index element={<HomePage />} />
            <Route path="inventory" element={<InventoryPage />} />
            <Route path="inventory/products/new" element={<RequireRole role="owner"><ProductFormPage /></RequireRole>} />
            <Route path="inventory/products/:productId" element={<ProductDetailsRoute />} />
            <Route path="inventory/products/:productId/edit" element={<RequireRole role="owner"><ProductFormRoute /></RequireRole>} />
            <Route path="sales" element={<SalesPage />} />
            <Route path="sales/:saleId" element={<SaleDetailsPage />} />
            <Route path="sales/new" element={<RequireRole role="owner"><SaleCreatePage /></RequireRole>} />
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
    </UncertainStockOperationProvider>
  )
}

export default App
