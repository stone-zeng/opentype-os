export type ThemePreference = 'system' | 'light' | 'dark'

export const THEME_OPTIONS = ['system', 'light', 'dark'] as const
export const THEME_STORAGE_KEY = 'opentype-os:theme'

export function parseThemePreference(value: string | null | undefined): ThemePreference {
  if (value === 'light' || value === 'dark' || value === 'system') {
    return value
  }
  return 'system'
}

export function readStoredTheme(storage?: Pick<Storage, 'getItem'> | null): ThemePreference {
  try {
    return parseThemePreference(storage?.getItem(THEME_STORAGE_KEY))
  } catch {
    return 'system'
  }
}

export function writeStoredTheme(
  theme: ThemePreference,
  storage?: Pick<Storage, 'setItem' | 'removeItem'> | null,
): void {
  try {
    if (!storage) return
    if (theme === 'system') {
      storage.removeItem(THEME_STORAGE_KEY)
    } else {
      storage.setItem(THEME_STORAGE_KEY, theme)
    }
  } catch {
    // Ignore storage errors in restricted contexts.
  }
}

export function applyThemeToRoot(theme: ThemePreference, root?: HTMLElement | null): void {
  if (!root) return
  if (theme === 'system') {
    delete root.dataset.theme
  } else {
    root.dataset.theme = theme
  }
}
