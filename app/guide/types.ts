import type { AxesState, AxisTag, FeatureKey, FeaturesState } from '../data/controls'
import type { SelectionRange } from '../terminal/edit'
import type { GuideCopyKey } from './copy'

export type GuidePanel = 'playback' | 'debugger' | 'cursor' | 'video' | 'display' | 'source' | null

export type GuideWaitStep =
  | { readonly kind: 'awaitExecute'; readonly key: GuideCopyKey }
  | {
      readonly kind: 'awaitEdit'
      readonly key: GuideCopyKey
      readonly match?: 'changed' | 'contains'
      readonly token?: string
    }
  | {
      readonly kind: 'awaitAxis'
      readonly key: GuideCopyKey
      readonly axis: AxisTag | readonly AxisTag[]
      readonly target: number
      readonly op?: 'eq' | 'lte' | 'gte' | 'changed'
      readonly hold?: boolean
    }
  | {
      readonly kind: 'awaitFeature'
      readonly key: GuideCopyKey
      readonly feature: FeatureKey
      readonly expected: boolean | string
    }
  | {
      readonly kind: 'awaitAction'
      readonly key: GuideCopyKey
      readonly action: 'videoPlay' | 'videoPause' | 'openSource'
    }
  | { readonly kind: 'suggest'; readonly key: GuideCopyKey }

export type GuideStep =
  | { readonly kind: 'replace'; readonly text: string }
  | { readonly kind: 'type'; readonly text: string; readonly ensureTerminated?: boolean }
  | { readonly kind: 'execute' }
  | { readonly kind: 'openPanel'; readonly panel: GuidePanel }
  | { readonly kind: 'setAxis'; readonly axis: AxisTag; readonly value: number }
  | { readonly kind: 'setFeature'; readonly feature: FeatureKey; readonly value: boolean | string }
  | { readonly kind: 'message'; readonly key: GuideCopyKey }
  | GuideWaitStep

export interface GuideChapter {
  readonly id: string
  readonly number: string
  readonly titleKey: GuideCopyKey
  readonly steps: readonly GuideStep[]
}

export type GuideUserEvent =
  | { readonly kind: 'edit'; readonly text: string }
  | { readonly kind: 'execute'; readonly text: string }
  | { readonly kind: 'axis'; readonly axis: AxisTag; readonly value: number }
  | { readonly kind: 'feature'; readonly feature: FeatureKey; readonly value: boolean | string }
  | { readonly kind: 'action'; readonly action: 'videoPlay' | 'videoPause' | 'openSource' }

export interface GuideClock {
  delay: (ms: number, signal: AbortSignal) => Promise<void>
}

export interface SessionSnapshot {
  text: string
  selection: SelectionRange
  axes: AxesState
  features: FeaturesState
}

export type GuideMode = 'idle' | 'intro' | 'chapter'

export interface GuideRunState {
  mode: GuideMode
  chapterId: string | null
  stepIndex: number
  running: boolean
  interrupted: boolean
  waitingStep: GuideWaitStep | null
  waitSatisfied: boolean
  messageKey: GuideCopyKey | null
}

export const INITIAL_GUIDE_STATE: GuideRunState = {
  mode: 'idle',
  chapterId: null,
  stepIndex: 0,
  running: false,
  interrupted: false,
  waitingStep: null,
  waitSatisfied: false,
  messageKey: null,
}

export function isWaitStep(step: GuideStep): step is GuideWaitStep {
  return (
    step.kind === 'awaitExecute' ||
    step.kind === 'awaitEdit' ||
    step.kind === 'awaitAxis' ||
    step.kind === 'awaitFeature' ||
    step.kind === 'awaitAction' ||
    step.kind === 'suggest'
  )
}

export function createBrowserClock(): GuideClock {
  return {
    delay: (ms, signal) =>
      new Promise<void>((resolve) => {
        if (signal.aborted) {
          resolve()
          return
        }
        const onAbort = () => {
          clearTimeout(timer)
          resolve()
        }
        const timer = window.setTimeout(() => {
          signal.removeEventListener('abort', onAbort)
          resolve()
        }, ms)
        signal.addEventListener('abort', onAbort, { once: true })
      }),
  }
}
