import {
  AXIS_META,
  AXIS_ORDER,
  DEFAULT_AXES,
  DEFAULT_FEATURES,
  cloneAxes,
  cloneFeatures,
  type AxesState,
  type AxisTag,
  type ControlGroupId,
  type FeaturesState,
} from '../data/controls'
import { commandSegments } from './edit'
import type { ResolvedLayout } from './layout'

export function clampAxisValue(axis: AxisTag, value: number): number {
  const meta = AXIS_META[axis]
  if (!Number.isFinite(value)) return meta.defaultValue
  const clamped = Math.min(meta.max, Math.max(meta.min, value))
  return meta.step === 1 ? Math.round(clamped) : Math.round(clamped * 100) / 100
}

export function formatFontVariationSettings(axes: Readonly<AxesState>): string {
  const parts: string[] = []
  for (const tag of AXIS_ORDER) {
    const value = axes[tag]
    if (value !== DEFAULT_AXES[tag]) {
      parts.push(`'${tag}' ${value}`)
    }
  }
  return parts.length > 0 ? parts.join(', ') : 'normal'
}

export function countCompletedCommands(text: string): number {
  const segments = commandSegments(text)
  return Math.max(0, segments.length - 1)
}

export function hasByeCommand(text: string): boolean {
  const segments = commandSegments(text)
  for (let i = 0; i < segments.length - 1; i += 1) {
    const seg = segments[i]
    if (text.slice(seg.start, seg.end).trim() === 'bye') {
      return true
    }
  }
  return false
}

export function hasNonDefaultControls(
  axes: Readonly<AxesState>,
  features: Readonly<FeaturesState>,
): boolean {
  for (const tag of AXIS_ORDER) {
    if (axes[tag] !== DEFAULT_AXES[tag]) return true
  }
  return (
    features.calt !== DEFAULT_FEATURES.calt ||
    features.cv01 !== DEFAULT_FEATURES.cv01 ||
    features.debugView !== DEFAULT_FEATURES.debugView ||
    features.layoutMode !== DEFAULT_FEATURES.layoutMode
  )
}

export function resetControlGroup(
  group: ControlGroupId,
  axes: Readonly<AxesState>,
  features: Readonly<FeaturesState>,
): { axes: AxesState; features: FeaturesState } {
  const nextAxes = cloneAxes(axes)
  const nextFeatures = cloneFeatures(features)

  for (const tag of AXIS_ORDER) {
    if (AXIS_META[tag].group === group) {
      nextAxes[tag] = DEFAULT_AXES[tag]
    }
  }

  if (group === 'debugger') {
    nextFeatures.debugView = DEFAULT_FEATURES.debugView
  } else if (group === 'display') {
    nextFeatures.calt = DEFAULT_FEATURES.calt
    nextFeatures.cv01 = DEFAULT_FEATURES.cv01
    nextFeatures.layoutMode = DEFAULT_FEATURES.layoutMode
    nextFeatures.manual = { ...DEFAULT_FEATURES.manual }
  }

  return { axes: nextAxes, features: nextFeatures }
}

export function isGroupModified(
  group: ControlGroupId,
  axes: Readonly<AxesState>,
  features: Readonly<FeaturesState>,
): boolean {
  for (const tag of AXIS_ORDER) {
    if (AXIS_META[tag].group === group && axes[tag] !== DEFAULT_AXES[tag]) {
      return true
    }
  }
  if (group === 'debugger') {
    return features.debugView !== DEFAULT_FEATURES.debugView
  }
  if (group === 'display') {
    return (
      features.calt !== DEFAULT_FEATURES.calt ||
      features.cv01 !== DEFAULT_FEATURES.cv01 ||
      features.layoutMode !== DEFAULT_FEATURES.layoutMode
    )
  }
  return false
}

export function resetAllControls(): { axes: AxesState; features: FeaturesState } {
  return {
    axes: cloneAxes(DEFAULT_AXES),
    features: cloneFeatures(DEFAULT_FEATURES),
  }
}

export function hasReplayConflictForVideo(axes: Readonly<AxesState>): boolean {
  return axes.HIST !== DEFAULT_AXES.HIST || axes.STEP !== DEFAULT_AXES.STEP
}

export function restoreReplayDefaults(axes: Readonly<AxesState>): AxesState {
  return {
    ...cloneAxes(axes),
    HIST: DEFAULT_AXES.HIST,
    STEP: DEFAULT_AXES.STEP,
  }
}

export interface StatusSummaryItem {
  label: string
  kind: 'param' | 'grid'
}

export function formatStatusSummary(input: {
  axes: Readonly<AxesState>
  features: Readonly<FeaturesState>
  layout?: ResolvedLayout
}): StatusSummaryItem[] {
  const { axes, features, layout } = input
  const items: StatusSummaryItem[] = []

  if (axes.HIST !== DEFAULT_AXES.HIST) {
    items.push({ label: `HIST ${axes.HIST}`, kind: 'param' })
  }
  if (axes.STEP !== DEFAULT_AXES.STEP) {
    items.push({ label: `STEP ${axes.STEP}`, kind: 'param' })
  }
  if (axes.CURX !== DEFAULT_AXES.CURX || axes.CURY !== DEFAULT_AXES.CURY) {
    items.push({ label: `CUR ${axes.CURX},${axes.CURY}`, kind: 'param' })
  }
  if (axes.TIME !== DEFAULT_AXES.TIME) {
    items.push({ label: `TIME ${Number(axes.TIME.toFixed(1))}`, kind: 'param' })
  }
  if (features.debugView !== null) {
    items.push({ label: features.debugView, kind: 'param' })
  }
  if (!features.calt) {
    items.push({ label: '1-line', kind: 'param' })
  }
  if (features.cv01) {
    items.push({ label: 'cv01', kind: 'param' })
  }
  if (features.layoutMode === 'manual') {
    items.push({ label: 'Manual', kind: 'param' })
  }
  if (layout && features.calt) {
    items.push({ label: `${layout.cols}×${layout.rows}`, kind: 'grid' })
  }

  return items
}
