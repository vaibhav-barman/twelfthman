import './landing/landing.css'
import App from './App'
import { useSession } from './auth'
import { Login } from './components/Login'

/** The dashboard needs a session: show Login until there is one, and again after logout or a 401. */
export default function DashboardRoute() {
  const session = useSession()
  if (!session) return <Login />
  // Keyed by user so switching users never shows the previous user's state.
  return <App key={session.user_id} />
}
