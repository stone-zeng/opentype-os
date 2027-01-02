import {
  DEFAULT_MANUAL_LAYOUT,
  type DebugView,
  type LayoutMode,
  type ManualLayout,
} from '../terminal/layout'

export type AxisTag = 'HIST' | 'STEP' | 'CURX' | 'CURY' | 'TIME'

export type FeatureKey =
  | 'calt'
  | 'cv01'
  | 'debugView'
  | 'layoutMode'
  | 'topGraphics'
  | 'compactRows'
  | 'wideCols'

export type ControlGroupId = 'playback' | 'debugger' | 'cursor' | 'video' | 'display'

export const CONTROL_GROUPS: readonly { readonly id: ControlGroupId; readonly label: string }[] = [
  { id: 'playback', label: 'Playback' },
  { id: 'debugger', label: 'Debugger' },
  { id: 'cursor', label: 'Cursor' },
  { id: 'video', label: 'Video' },
  { id: 'display', label: 'Display' },
]

export const DEBUG_VIEWS: readonly {
  readonly value: Exclude<DebugView, null>
  readonly label: string
}[] = [
  { value: 'ss01', label: 'Registers' },
  { value: 'ss02', label: 'Memory' },
  { value: 'ss03', label: 'Disk' },
  { value: 'ss04', label: 'Disasm' },
  { value: 'ss05', label: 'IPC' },
]

export const MANUAL_LAYOUT_OPTIONS: readonly {
  readonly key: keyof ManualLayout
  readonly label: string
  readonly tag: 'ss11' | 'ss12' | 'ss13'
}[] = [
  { key: 'topGraphics', label: 'Top Graphics', tag: 'ss11' },
  { key: 'compactRows', label: '16 Rows', tag: 'ss12' },
  { key: 'wideCols', label: '48 Cols', tag: 'ss13' },
]

export interface AxisMeta {
  readonly tag: AxisTag
  readonly label: string
  readonly min: number
  readonly max: number
  readonly step: number
  readonly defaultValue: number
  readonly group: ControlGroupId
}

export const AXIS_ORDER: readonly AxisTag[] = ['HIST', 'STEP', 'CURX', 'CURY', 'TIME']

export const AXIS_META: Readonly<Record<AxisTag, AxisMeta>> = {
  HIST: {
    tag: 'HIST',
    label: 'History',
    min: 0,
    max: 33,
    step: 1,
    defaultValue: 33,
    group: 'playback',
  },
  STEP: {
    tag: 'STEP',
    label: 'Step',
    min: 0,
    max: 65,
    step: 1,
    defaultValue: 65,
    group: 'debugger',
  },
  CURX: {
    tag: 'CURX',
    label: 'Cursor X',
    min: 0,
    max: 255,
    step: 1,
    defaultValue: 128,
    group: 'cursor',
  },
  CURY: {
    tag: 'CURY',
    label: 'Cursor Y',
    min: 0,
    max: 255,
    step: 1,
    defaultValue: 128,
    group: 'cursor',
  },
  TIME: {
    tag: 'TIME',
    label: 'Timeline',
    min: 0,
    max: 1000,
    step: 0.5,
    defaultValue: 0,
    group: 'video',
  },
}

export type AxesState = Record<AxisTag, number>

export const DEFAULT_AXES: Readonly<AxesState> = {
  HIST: AXIS_META.HIST.defaultValue,
  STEP: AXIS_META.STEP.defaultValue,
  CURX: AXIS_META.CURX.defaultValue,
  CURY: AXIS_META.CURY.defaultValue,
  TIME: AXIS_META.TIME.defaultValue,
}

export interface FeaturesState {
  calt: boolean
  cv01: boolean
  debugView: DebugView
  layoutMode: LayoutMode
  manual: ManualLayout
}

export const DEFAULT_FEATURES: Readonly<FeaturesState> = {
  calt: true,
  cv01: false,
  debugView: null,
  layoutMode: 'auto',
  manual: DEFAULT_MANUAL_LAYOUT,
}

export function cloneAxes(axes: Readonly<AxesState>): AxesState {
  return {
    HIST: axes.HIST,
    STEP: axes.STEP,
    CURX: axes.CURX,
    CURY: axes.CURY,
    TIME: axes.TIME,
  }
}

export function cloneFeatures(features: Readonly<FeaturesState>): FeaturesState {
  return {
    calt: features.calt,
    cv01: features.cv01,
    debugView: features.debugView,
    layoutMode: features.layoutMode,
    manual: {
      topGraphics: features.manual.topGraphics,
      compactRows: features.manual.compactRows,
      wideCols: features.manual.wideCols,
    },
  }
}
