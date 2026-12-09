import { MutationCache, QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom'

import { AuthProvider, useAuth } from '@/auth/AuthProvider'
import Layout from '@/components/Layout'
import { ToastProvider } from '@/components/toast'
import Login from '@/pages/Login'
import Messages from '@/pages/Messages'
import Overview from '@/pages/Overview'
import RentDetail from '@/pages/RentDetail'
import RentList from '@/pages/RentList'
import Replies from '@/pages/Replies'
import Rooms from '@/pages/Rooms'
import Settings from '@/pages/Settings'
import TenantDetail from '@/pages/TenantDetail'
import Tenants from '@/pages/Tenants'
import WhatsApp from '@/pages/WhatsApp'
import '@/styles/globals.css'

const queryClient: QueryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 10_000, refetchOnWindowFocus: true, retry: 1 } },
  // After any successful change, refresh everything on screen (lists, counts, badges).
  mutationCache: new MutationCache({ onSuccess: () => queryClient.invalidateQueries() }),
})

function RequireAuth({ children }: { children: ReactNode }) {
  const { user, loading } = useAuth()
  const location = useLocation()
  if (loading) return <div className="cs-muted grid min-h-full place-items-center">Loading…</div>
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />
  return <>{children}</>
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <BrowserRouter>
          <AuthProvider>
            <Routes>
              <Route path="/login" element={<Login />} />
              <Route element={<RequireAuth><Layout /></RequireAuth>}>
                <Route index element={<Overview />} />
                <Route path="rent" element={<RentList />} />
                <Route path="rent/:id" element={<RentDetail />} />
                <Route path="tenants" element={<Tenants />} />
                <Route path="tenants/:id" element={<TenantDetail />} />
                <Route path="rooms" element={<Rooms />} />
                <Route path="properties" element={<Navigate to="/rooms" replace />} />
                <Route path="whatsapp" element={<WhatsApp />} />
                <Route path="messages" element={<Messages />} />
                <Route path="replies" element={<Replies />} />
                <Route path="settings" element={<Settings />} />
                <Route path="*" element={<Navigate to="/" replace />} />
              </Route>
            </Routes>
          </AuthProvider>
        </BrowserRouter>
      </ToastProvider>
    </QueryClientProvider>
  </StrictMode>,
)
