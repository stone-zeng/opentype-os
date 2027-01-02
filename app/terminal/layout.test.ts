import { describe, expect, it } from 'vite-plus/test'
import { DEFAULT_MANUAL_LAYOUT, resolveLayout, type DebugView } from './layout'

const baseInput = {
  mode: 'auto' as const,
  manual: DEFAULT_MANUAL_LAYOUT,
  calt: true,
  cv01: false,
  debugView: null as DebugView,
}

describe('resolveLayout breakpoints (auto mode)', () => {
  it('selects 32×16 with top graphics below 640px', () => {
    expect(resolveLayout({ ...baseInput, viewportWidth: 639 })).toEqual({
      cols: 32,
      rows: 16,
      topGraphics: true,
      compactRows: true,
      wideCols: false,
      layoutIgnored: false,
      fontFeatureSettings: "'ss11' 1, 'ss12' 1",
      cssVars: {
        '--term-w': '19.2em',
        '--term-h': '20.83em',
        '--screen-w': 'var(--term-w)',
        '--screen-h': 'calc(var(--vga-size) + var(--vga-row-gap) + var(--term-h))',
      },
    })
  })

  it('selects default 32×24 with side graphics from 640px to 1023px', () => {
    for (const viewportWidth of [640, 1023]) {
      expect(resolveLayout({ ...baseInput, viewportWidth })).toEqual({
        cols: 32,
        rows: 24,
        topGraphics: false,
        compactRows: false,
        wideCols: false,
        layoutIgnored: false,
        fontFeatureSettings: 'normal',
        cssVars: {
          '--term-w': '19.2em',
          '--term-h': '31.23em',
          '--screen-w': 'calc(var(--term-w) + var(--vga-gap) + var(--vga-size))',
          '--screen-h': 'var(--term-h)',
        },
      })
    }
  })

  it('selects 48×24 with side graphics at and above 1024px', () => {
    expect(resolveLayout({ ...baseInput, viewportWidth: 1024 })).toEqual({
      cols: 48,
      rows: 24,
      topGraphics: false,
      compactRows: false,
      wideCols: true,
      layoutIgnored: false,
      fontFeatureSettings: "'ss13' 1",
      cssVars: {
        '--term-w': '28.8em',
        '--term-h': '31.23em',
        '--screen-w': 'calc(var(--term-w) + var(--vga-gap) + var(--vga-size))',
        '--screen-h': 'var(--term-h)',
      },
    })
  })
})

describe('resolveLayout manual mode', () => {
  it('combines ss11, ss12, and ss13 independently of viewport width', () => {
    expect(
      resolveLayout({
        ...baseInput,
        viewportWidth: 1440,
        mode: 'manual',
        manual: { topGraphics: true, compactRows: true, wideCols: true },
      }),
    ).toEqual({
      cols: 48,
      rows: 16,
      topGraphics: true,
      compactRows: true,
      wideCols: true,
      layoutIgnored: false,
      fontFeatureSettings: "'ss11' 1, 'ss12' 1, 'ss13' 1",
      cssVars: {
        '--term-w': '28.8em',
        '--term-h': '20.83em',
        '--screen-w': 'var(--term-w)',
        '--screen-h': 'calc(var(--vga-size) + var(--vga-row-gap) + var(--term-h))',
      },
    })
  })

  it('supports manual 48×24 with top graphics', () => {
    const resolved = resolveLayout({
      ...baseInput,
      viewportWidth: 500,
      mode: 'manual',
      manual: { topGraphics: true, compactRows: false, wideCols: true },
    })
    expect(resolved.fontFeatureSettings).toBe("'ss11' 1, 'ss13' 1")
    expect(resolved.cols).toBe(48)
    expect(resolved.rows).toBe(24)
    expect(resolved.cssVars['--term-w']).toBe('28.8em')
    expect(resolved.cssVars['--term-h']).toBe('31.23em')
  })
})

describe('resolveLayout calt, cv01, and debug views', () => {
  it('collapses to 1-line and ignores ss11-ss13 when calt is disabled', () => {
    const resolved = resolveLayout({
      ...baseInput,
      viewportWidth: 1440,
      calt: false,
      cv01: true,
    })
    expect(resolved.layoutIgnored).toBe(true)
    expect(resolved.fontFeatureSettings).toBe("'calt' 0, 'cv01' 1")
    expect(resolved.cssVars).toEqual({
      '--term-w': 'auto',
      '--term-h': '1.33em',
      '--screen-w': 'auto',
      '--screen-h': '1.33em',
    })
  })

  it('appends cv01 when enabled in normal layout', () => {
    expect(
      resolveLayout({ ...baseInput, viewportWidth: 800, cv01: true }).fontFeatureSettings,
    ).toBe("'cv01' 1")
    expect(
      resolveLayout({ ...baseInput, viewportWidth: 1280, cv01: true }).fontFeatureSettings,
    ).toBe("'ss13' 1, 'cv01' 1")
  })

  it('forces 32×24 without side VGA and ignores ss11-ss13 for ss01-ss05', () => {
    const views: DebugView[] = ['ss01', 'ss02', 'ss03', 'ss04', 'ss05']
    for (const debugView of views) {
      const resolved = resolveLayout({
        ...baseInput,
        viewportWidth: 1440,
        mode: 'manual',
        manual: { topGraphics: true, compactRows: true, wideCols: true },
        debugView,
      })
      expect(resolved.layoutIgnored).toBe(true)
      expect(resolved.cols).toBe(32)
      expect(resolved.rows).toBe(24)
      expect(resolved.fontFeatureSettings).toBe(`'${debugView}' 1`)
      expect(resolved.cssVars).toEqual({
        '--term-w': '19.2em',
        '--term-h': '31.23em',
        '--screen-w': 'var(--term-w)',
        '--screen-h': 'var(--term-h)',
      })
    }
  })

  it('combines calt 0 with debugView while keeping 1-line dimensions', () => {
    const resolved = resolveLayout({
      ...baseInput,
      viewportWidth: 1200,
      calt: false,
      debugView: 'ss04',
    })
    expect(resolved.layoutIgnored).toBe(true)
    expect(resolved.fontFeatureSettings).toBe("'calt' 0, 'ss04' 1")
    expect(resolved.cssVars['--screen-h']).toBe('1.33em')
  })
})
