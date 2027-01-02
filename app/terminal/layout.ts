export type DebugView = 'ss01' | 'ss02' | 'ss03' | 'ss04' | 'ss05' | null
export type LayoutMode = 'auto' | 'manual'

export interface ManualLayout {
  topGraphics: boolean
  compactRows: boolean
  wideCols: boolean
}

export interface LayoutInput {
  viewportWidth: number
  mode: LayoutMode
  manual: ManualLayout
  calt: boolean
  cv01: boolean
  debugView: DebugView
}

export interface LayoutCssVars {
  '--term-w': string
  '--term-h': string
  '--screen-w': string
  '--screen-h': string
}

export interface ResolvedLayout {
  cols: 32 | 48
  rows: 16 | 24
  topGraphics: boolean
  compactRows: boolean
  wideCols: boolean
  layoutIgnored: boolean
  fontFeatureSettings: string
  cssVars: LayoutCssVars
}

export const DEFAULT_MANUAL_LAYOUT: Readonly<ManualLayout> = {
  topGraphics: false,
  compactRows: false,
  wideCols: false,
}

const COMPACT_BREAKPOINT = 640
const WIDE_BREAKPOINT = 1024
const TERM_W_32 = '19.2em'
const TERM_W_48 = '28.8em'
const TERM_H_16 = '20.83em'
const TERM_H_24 = '31.23em'
const SINGLE_LINE_H = '1.33em'

export function resolveLayout(input: LayoutInput): ResolvedLayout {
  const layoutIgnored = !input.calt || input.debugView !== null

  const active =
    input.mode === 'manual'
      ? input.manual
      : {
          topGraphics: input.viewportWidth < COMPACT_BREAKPOINT,
          compactRows: input.viewportWidth < COMPACT_BREAKPOINT,
          wideCols: input.viewportWidth >= WIDE_BREAKPOINT,
        }

  const { topGraphics, compactRows, wideCols } = active
  const cols: 32 | 48 = input.debugView !== null ? 32 : wideCols ? 48 : 32
  const rows: 16 | 24 = input.debugView !== null ? 24 : compactRows ? 16 : 24

  const features: string[] = []
  if (!input.calt) {
    features.push("'calt' 0")
  }
  if (input.debugView !== null) {
    features.push(`'${input.debugView}' 1`)
  }
  if (!layoutIgnored) {
    if (topGraphics) features.push("'ss11' 1")
    if (compactRows) features.push("'ss12' 1")
    if (wideCols) features.push("'ss13' 1")
  }
  if (input.cv01) {
    features.push("'cv01' 1")
  }
  const fontFeatureSettings = features.length > 0 ? features.join(', ') : 'normal'

  let cssVars: LayoutCssVars
  if (!input.calt) {
    cssVars = {
      '--term-w': 'auto',
      '--term-h': SINGLE_LINE_H,
      '--screen-w': 'auto',
      '--screen-h': SINGLE_LINE_H,
    }
  } else if (input.debugView !== null) {
    cssVars = {
      '--term-w': TERM_W_32,
      '--term-h': TERM_H_24,
      '--screen-w': 'var(--term-w)',
      '--screen-h': 'var(--term-h)',
    }
  } else {
    cssVars = {
      '--term-w': cols === 48 ? TERM_W_48 : TERM_W_32,
      '--term-h': rows === 16 ? TERM_H_16 : TERM_H_24,
      '--screen-w': topGraphics
        ? 'var(--term-w)'
        : 'calc(var(--term-w) + var(--vga-gap) + var(--vga-size))',
      '--screen-h': topGraphics
        ? 'calc(var(--vga-size) + var(--vga-row-gap) + var(--term-h))'
        : 'var(--term-h)',
    }
  }

  return {
    cols,
    rows,
    topGraphics,
    compactRows,
    wideCols,
    layoutIgnored,
    fontFeatureSettings,
    cssVars,
  }
}
