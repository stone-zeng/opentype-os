import { createSignal, onSettled } from 'solid-js'
import {
  THEME_OPTIONS,
  THEME_STORAGE_KEY,
  applyThemeToRoot,
  parseThemePreference,
  readStoredTheme,
  writeStoredTheme,
  type ThemePreference,
} from '../../terminal/theme'
import { DeviceDesktopIcon, MoonIcon, SunIcon } from '../icons'

const THEME_LABELS: Record<ThemePreference, string> = {
  system: 'System',
  light: 'Light',
  dark: 'Dark',
}

const THEME_ICONS: Record<ThemePreference, typeof DeviceDesktopIcon> = {
  system: DeviceDesktopIcon,
  light: SunIcon,
  dark: MoonIcon,
}

export function ThemeToggle() {
  const [theme, setTheme] = createSignal<ThemePreference>('system')

  const selectTheme = (next: ThemePreference) => {
    setTheme(next)
    writeStoredTheme(next, window.localStorage)
    applyThemeToRoot(next, document.documentElement)
  }

  onSettled(() => {
    const initial = readStoredTheme(window.localStorage)
    setTheme(initial)
    applyThemeToRoot(initial, document.documentElement)

    const controller = new AbortController()
    window.addEventListener(
      'storage',
      (event) => {
        if (event.key !== THEME_STORAGE_KEY) return
        const synced = parseThemePreference(event.newValue)
        setTheme(synced)
        applyThemeToRoot(synced, document.documentElement)
      },
      { signal: controller.signal },
    )
    return () => controller.abort()
  })

  return (
    <div
      role="radiogroup"
      aria-label="Color theme"
      class="border-edge bg-canvas inline-flex items-center rounded-md border p-0.5"
    >
      {THEME_OPTIONS.map((option) => {
        const Icon = THEME_ICONS[option]
        return (
          <button
            type="button"
            role="radio"
            aria-checked={theme() === option ? 'true' : 'false'}
            aria-label={`Use ${THEME_LABELS[option].toLowerCase()} theme`}
            title={THEME_LABELS[option]}
            onClick={() => selectTheme(option)}
            class="hover:text-fg aria-checked:bg-subtle aria-checked:text-fg inline-flex size-6 cursor-pointer items-center justify-center rounded transition-colors duration-150"
          >
            <Icon class="size-3.5" />
          </button>
        )
      })}
    </div>
  )
}
