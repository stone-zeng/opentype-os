import { describe, expect, it } from 'vite-plus/test'
import {
  THEME_STORAGE_KEY,
  applyThemeToRoot,
  parseThemePreference,
  readStoredTheme,
  writeStoredTheme,
} from './theme'

function createMemoryStorage(initial: Record<string, string> = {}) {
  const map = new Map(Object.entries(initial))
  return {
    getItem: (key: string) => map.get(key) ?? null,
    setItem: (key: string, value: string) => {
      map.set(key, value)
    },
    removeItem: (key: string) => {
      map.delete(key)
    },
    snapshot: () => Object.fromEntries(map.entries()),
  }
}

describe('parseThemePreference', () => {
  it('accepts valid theme preferences and falls back to system', () => {
    expect(parseThemePreference('light')).toBe('light')
    expect(parseThemePreference('dark')).toBe('dark')
    expect(parseThemePreference('system')).toBe('system')
    expect(parseThemePreference('sepia')).toBe('system')
    expect(parseThemePreference(null)).toBe('system')
    expect(parseThemePreference(undefined)).toBe('system')
  })
})

describe('theme storage helpers', () => {
  it('reads stored theme safely and falls back to system on errors', () => {
    const storage = createMemoryStorage({ [THEME_STORAGE_KEY]: 'dark' })
    expect(readStoredTheme(storage)).toBe('dark')
    expect(readStoredTheme(null)).toBe('system')
    expect(
      readStoredTheme({
        getItem: () => {
          throw new Error('denied')
        },
      }),
    ).toBe('system')
  })

  it('writes explicit themes and clears storage for system', () => {
    const storage = createMemoryStorage()
    writeStoredTheme('light', storage)
    expect(storage.snapshot()).toEqual({ [THEME_STORAGE_KEY]: 'light' })

    writeStoredTheme('dark', storage)
    expect(storage.snapshot()).toEqual({ [THEME_STORAGE_KEY]: 'dark' })

    writeStoredTheme('system', storage)
    expect(storage.snapshot()).toEqual({})
  })

  it('ignores storage write errors', () => {
    expect(() =>
      writeStoredTheme('dark', {
        setItem: () => {
          throw new Error('quota')
        },
        removeItem: () => {
          throw new Error('quota')
        },
      }),
    ).not.toThrow()
  })
})

describe('applyThemeToRoot', () => {
  it('sets dataset.theme for light/dark and removes it for system', () => {
    const root = { dataset: {} as DOMStringMap } as HTMLElement

    applyThemeToRoot('dark', root)
    expect(root.dataset.theme).toBe('dark')

    applyThemeToRoot('light', root)
    expect(root.dataset.theme).toBe('light')

    applyThemeToRoot('system', root)
    expect('theme' in root.dataset).toBe(false)
  })
})
