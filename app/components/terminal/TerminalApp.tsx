import { StatusBar } from './StatusBar'
import { TerminalSurface } from './TerminalSurface'

export function TerminalApp() {
  return (
    <div class="flex h-dvh w-full flex-col">
      <main class="flex min-h-0 flex-1 overflow-auto p-4 sm:p-6">
        <TerminalSurface />
      </main>
      <StatusBar />
    </div>
  )
}
