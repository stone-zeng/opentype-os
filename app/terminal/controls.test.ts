import { describe, expect, it } from 'vite-plus/test'
import { DEFAULT_AXES, DEFAULT_FEATURES, cloneAxes, cloneFeatures } from '../data/controls'
import {
  clampAxisValue,
  countCompletedCommands,
  formatFontVariationSettings,
  formatStatusSummary,
  hasByeCommand,
  hasNonDefaultControls,
  hasReplayConflictForVideo,
  isGroupModified,
  resetAllControls,
  resetControlGroup,
  restoreReplayDefaults,
} from './controls'
import { resolveLayout } from './layout'

describe('clampAxisValue', () => {
  it('clamps bounds and rounds integer axes', () => {
    expect(clampAxisValue('HIST', -5)).toBe(0)
    expect(clampAxisValue('HIST', 99)).toBe(33)
    expect(clampAxisValue('HIST', 12.6)).toBe(13)
    expect(clampAxisValue('HIST', Number.NaN)).toBe(33)
  })

  it('preserves decimals for TIME', () => {
    expect(clampAxisValue('TIME', 12.5)).toBe(12.5)
    expect(clampAxisValue('TIME', 12.3456)).toBe(12.35)
    expect(clampAxisValue('TIME', -1)).toBe(0)
    expect(clampAxisValue('TIME', 1200)).toBe(1000)
    expect(clampAxisValue('TIME', Number.POSITIVE_INFINITY)).toBe(0)
  })
})

describe('formatFontVariationSettings', () => {
  it('returns normal when all axes match defaults', () => {
    expect(formatFontVariationSettings(DEFAULT_AXES)).toBe('normal')
  })

  it('formats only non-default axes in canonical order', () => {
    const axes = { ...cloneAxes(DEFAULT_AXES), TIME: 25.5, HIST: 1 }
    expect(formatFontVariationSettings(axes)).toBe("'HIST' 1, 'TIME' 25.5")
  })
})

describe('countCompletedCommands and hasByeCommand', () => {
  it('counts completed commands ignoring HTML entity semicolons', () => {
    expect(countCompletedCommands('$')).toBe(0)
    expect(countCompletedCommands('$echo hi')).toBe(0)
    expect(countCompletedCommands('$echo hi;')).toBe(1)
    expect(countCompletedCommands('$write f hi;cat f;')).toBe(2)
    expect(countCompletedCommands('$chrome <a>A &amp; B</a>;')).toBe(1)
  })

  it('detects complete bye commands matching lock_shutdown semantics', () => {
    expect(hasByeCommand('$bye;')).toBe(true)
    expect(hasByeCommand('$echo hi; bye ;cat f;')).toBe(true)
    expect(hasByeCommand('$bye')).toBe(false)
    expect(hasByeCommand('$echo bye;')).toBe(false)
    expect(hasByeCommand('$chrome <a>bye;</a>')).toBe(false)
    expect(hasByeCommand('$chrome <a>x &amp; y</a>;')).toBe(false)
  })
})

describe('hasNonDefaultControls and resetControlGroup', () => {
  it('detects default and modified states', () => {
    expect(hasNonDefaultControls(DEFAULT_AXES, DEFAULT_FEATURES)).toBe(false)
    expect(hasNonDefaultControls({ ...DEFAULT_AXES, HIST: 1 }, DEFAULT_FEATURES)).toBe(true)
    expect(hasNonDefaultControls(DEFAULT_AXES, { ...DEFAULT_FEATURES, debugView: 'ss04' })).toBe(
      true,
    )
  })

  it('resets only the requested group', () => {
    const axes = { ...cloneAxes(DEFAULT_AXES), HIST: 1, STEP: 10, CURX: 200 }
    const features = { ...cloneFeatures(DEFAULT_FEATURES), debugView: 'ss04' as const }

    const playbackReset = resetControlGroup('playback', axes, features)
    expect(playbackReset.axes.HIST).toBe(33)
    expect(playbackReset.axes.STEP).toBe(10)
    expect(playbackReset.axes.CURX).toBe(200)
    expect(playbackReset.features.debugView).toBe('ss04')

    const debuggerReset = resetControlGroup('debugger', playbackReset.axes, playbackReset.features)
    expect(debuggerReset.axes.STEP).toBe(65)
    expect(debuggerReset.features.debugView).toBeNull()
    expect(debuggerReset.axes.CURX).toBe(200)
  })

  it('tracks modified state per group and supports global reset', () => {
    expect(isGroupModified('playback', DEFAULT_AXES, DEFAULT_FEATURES)).toBe(false)
    expect(isGroupModified('debugger', DEFAULT_AXES, DEFAULT_FEATURES)).toBe(false)
    expect(isGroupModified('cursor', DEFAULT_AXES, DEFAULT_FEATURES)).toBe(false)
    expect(isGroupModified('video', DEFAULT_AXES, DEFAULT_FEATURES)).toBe(false)
    expect(isGroupModified('display', DEFAULT_AXES, DEFAULT_FEATURES)).toBe(false)

    const axes = { ...cloneAxes(DEFAULT_AXES), STEP: 8, CURY: 190, TIME: 12.5 }
    const features = { ...cloneFeatures(DEFAULT_FEATURES), debugView: 'ss01' as const, cv01: true }
    expect(isGroupModified('playback', axes, features)).toBe(false)
    expect(isGroupModified('debugger', axes, features)).toBe(true)
    expect(isGroupModified('cursor', axes, features)).toBe(true)
    expect(isGroupModified('video', axes, features)).toBe(true)
    expect(isGroupModified('display', axes, features)).toBe(true)

    expect(resetAllControls()).toEqual({ axes: DEFAULT_AXES, features: DEFAULT_FEATURES })
  })

  it('detects and restores replay conflicts for video without clearing other axes', () => {
    expect(hasReplayConflictForVideo(DEFAULT_AXES)).toBe(false)
    const conflicted = { ...cloneAxes(DEFAULT_AXES), HIST: 2, STEP: 10, CURX: 210, TIME: 42 }
    expect(hasReplayConflictForVideo(conflicted)).toBe(true)
    expect(restoreReplayDefaults(conflicted)).toEqual({
      HIST: 33,
      STEP: 65,
      CURX: 210,
      CURY: 128,
      TIME: 42,
    })
  })
})

describe('formatStatusSummary', () => {
  it('shows grid dimensions when layout is provided and defaults are active', () => {
    const layout = resolveLayout({
      viewportWidth: 1280,
      mode: 'auto',
      manual: DEFAULT_FEATURES.manual,
      calt: true,
      cv01: false,
      debugView: null,
    })
    expect(formatStatusSummary({ axes: DEFAULT_AXES, features: DEFAULT_FEATURES, layout })).toEqual(
      [{ label: '48×24', kind: 'grid' }],
    )
  })

  it('includes modified axes and features without duplicating 1-line', () => {
    const axes = { ...cloneAxes(DEFAULT_AXES), HIST: 1, STEP: 12, CURX: 210, CURY: 190, TIME: 5.5 }
    const features = {
      ...cloneFeatures(DEFAULT_FEATURES),
      calt: false,
      cv01: true,
      debugView: 'ss04' as const,
      layoutMode: 'manual' as const,
    }
    const layout = resolveLayout({
      viewportWidth: 1280,
      mode: 'manual',
      manual: features.manual,
      calt: false,
      cv01: true,
      debugView: 'ss04',
    })
    expect(formatStatusSummary({ axes, features, layout })).toEqual([
      { label: 'HIST 1', kind: 'param' },
      { label: 'STEP 12', kind: 'param' },
      { label: 'CUR 210,190', kind: 'param' },
      { label: 'TIME 5.5', kind: 'param' },
      { label: 'ss04', kind: 'param' },
      { label: '1-line', kind: 'param' },
      { label: 'cv01', kind: 'param' },
      { label: 'Manual', kind: 'param' },
    ])
  })
})
