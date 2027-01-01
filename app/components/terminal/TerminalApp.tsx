import { TerminalSurface } from './TerminalSurface'

export function TerminalApp() {
  return (
    <main class="flex h-dvh w-full overflow-auto p-4 sm:p-6">
      <TerminalSurface />
    </main>
  )
}
