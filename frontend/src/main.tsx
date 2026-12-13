import { StrictMode, type ComponentType } from 'react'
import { createRoot } from 'react-dom/client'

// Each route is loaded on demand. Both share the base styles in landing/landing.css.
const isDashboard = /^\/dashboard\/?$/.test(window.location.pathname)

const loadRoute: () => Promise<{ default: ComponentType }> = isDashboard
  ? () => import('./dashboardRoute')
  : () => import('./landing')

document.title = isDashboard
  ? 'Twelfthman — Match-day dashboard'
  : 'Twelfthman — AI chatbot for fantasy cricket'

void loadRoute().then(({ default: Route }) => {
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <Route />
    </StrictMode>,
  )
})
