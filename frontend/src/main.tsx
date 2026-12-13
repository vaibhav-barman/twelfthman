import { StrictMode, type ComponentType } from 'react'
import { createRoot } from 'react-dom/client'

// Each route is loaded on demand so that only its own global stylesheet is applied:
// the dashboard's dark base styles never reach the landing page, and vice versa.
const isDashboard = /^\/dashboard\/?$/.test(window.location.pathname)

const loadRoute: () => Promise<{ default: ComponentType }> = isDashboard
  ? () => import('./dashboardRoute')
  : () => import('./landing')

document.title = isDashboard
  ? 'TWELFTHMAN — Autonomous Fantasy Cricket Match-Day Co-Pilot'
  : 'Twelfthman — AI chatbot for fantasy cricket'

void loadRoute().then(({ default: Route }) => {
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <Route />
    </StrictMode>,
  )
})
