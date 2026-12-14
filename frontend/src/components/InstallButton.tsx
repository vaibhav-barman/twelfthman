import { Download } from 'lucide-react'
import { useInstallPrompt } from '../useInstallPrompt'

export function InstallButton() {
  const { canInstall, install } = useInstallPrompt()
  if (!canInstall) return null
  return (
    <button
      type="button"
      onClick={() => void install()}
      className="inline-flex h-11 min-w-11 items-center gap-2 whitespace-nowrap rounded-full px-3 text-sm font-semibold text-tm-muted transition-colors hover:bg-tm-mist hover:text-tm-ink"
    >
      <Download className="h-4 w-4" aria-hidden="true" />
      Install app
    </button>
  )
}
