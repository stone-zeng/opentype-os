import type { AxesState, AxisTag, FeatureKey } from '../data/controls'
import { countCompletedCommands } from '../terminal/controls'
import { INTRO_TEXT } from './chapters'
import type { GuideCopyKey } from './copy'
import {
  INITIAL_GUIDE_STATE,
  isWaitStep,
  type GuideChapter,
  type GuideClock,
  type GuidePanel,
  type GuideRunState,
  type GuideUserEvent,
  type GuideWaitStep,
} from './types'

export const CHAR_DELAY_MS = 32
export const AFTER_EXECUTE_DELAY_MS = 220
export const INTRO_HOLD_MS = 900
export const REDUCED_INTRO_HOLD_MS = 500

export interface GuideRunnerCallbacks {
  onStateChange: (state: GuideRunState) => void
  onIntroDisplay: (text: string | null) => void
  onSetText: (text: string) => void
  onOpenPanel: (panel: GuidePanel) => void
  onSetAxis: (axis: AxisTag, value: number) => void
  onSetFeature: (feature: FeatureKey, value: boolean | string) => void
  onIntroComplete: () => void
  onChapterComplete: (chapterId: string) => void
}

export interface GuideRunnerOptions {
  clock: GuideClock
  getReducedMotion: () => boolean
  getText: () => string
  getAxes: () => AxesState
  callbacks: GuideRunnerCallbacks
  timings?: Partial<{
    charDelayMs: number
    afterExecuteDelayMs: number
    introHoldMs: number
    reducedIntroHoldMs: number
  }>
}

export interface GuideRunner {
  getState: () => GuideRunState
  runIntro: () => Promise<void>
  startChapter: (chapter: GuideChapter, fromStepIndex?: number) => Promise<void>
  restoreChapterWait: (chapter: GuideChapter, stepIndex: number, satisfied?: boolean) => void
  handleUserEvent: (event: GuideUserEvent) => void
  advance: () => 'continued' | 'chapterEnd' | 'noop'
  pause: () => void
  stop: () => void
}

const STEP_DONE_COPY: Partial<Record<GuideCopyKey, GuideCopyKey>> = {
  'ch01.editHello': 'ch01.editHelloDone',
  'ch02.editFirst': 'ch02.editFirstDone',
  'ch03.editQr': 'ch03.editQrDone',
  'ch04.editRow': 'ch04.editRowDone',
  'ch05.editText': 'ch05.editTextDone',
  'ch06.editAxis': 'ch06.editAxisDone',
  'ch07.tryLlm': 'ch07.tryLlmDone',
  'ch07.editOcr': 'ch07.editOcrDone',
  'ch08.editHtml': 'ch08.editHtmlDone',
  'ch09.aimBow': 'ch09.aimBowDone',
}

function axisTags(axis: AxisTag | readonly AxisTag[]): readonly AxisTag[] {
  return typeof axis === 'string' ? [axis] : axis
}

function matchesAxisWait(
  step: Extract<GuideWaitStep, { kind: 'awaitAxis' }>,
  value: number,
  baselineValue: number,
): boolean {
  const op = step.op ?? 'eq'
  if (op === 'lte') return value <= step.target
  if (op === 'gte') return value >= step.target
  if (op === 'changed') return value !== baselineValue
  return value === step.target
}

export function createGuideRunner(options: GuideRunnerOptions): GuideRunner {
  const { clock, getReducedMotion, getText, getAxes, callbacks } = options
  const charDelayMs = options.timings?.charDelayMs ?? CHAR_DELAY_MS
  const afterExecuteDelayMs = options.timings?.afterExecuteDelayMs ?? AFTER_EXECUTE_DELAY_MS
  const introHoldMs = options.timings?.introHoldMs ?? INTRO_HOLD_MS
  const reducedIntroHoldMs = options.timings?.reducedIntroHoldMs ?? REDUCED_INTRO_HOLD_MS

  let controller: AbortController | null = null
  let activeChapter: GuideChapter | null = null
  let state: GuideRunState = { ...INITIAL_GUIDE_STATE }
  let baselineText = '$'
  let baselineCommandCount = 0
  let baselineAxes: Partial<Record<AxisTag, number>> = {}

  const emitState = (next: GuideRunState) => {
    state = next
    callbacks.onStateChange(state)
  }

  const abortActive = () => {
    if (!controller) return
    const current = controller
    controller = null
    current.abort()
  }

  const abortIntro = () => {
    abortActive()
    callbacks.onIntroDisplay(null)
    emitState({ ...INITIAL_GUIDE_STATE })
  }

  const interruptChapter = () => {
    abortActive()
    emitState({
      ...state,
      running: false,
      interrupted: true,
      waitingStep: null,
      waitSatisfied: false,
      messageKey: 'guide.paused',
    })
  }

  const enterWaitStep = (
    chapter: GuideChapter,
    index: number,
    step: GuideWaitStep,
    satisfied = false,
  ) => {
    const currentText = getText()
    baselineText = currentText
    baselineCommandCount = countCompletedCommands(currentText)
    if (step.kind === 'awaitAxis') {
      const currentAxes = getAxes()
      baselineAxes = {}
      for (const tag of axisTags(step.axis)) {
        baselineAxes[tag] = currentAxes[tag]
      }
    }
    emitState({
      mode: 'chapter',
      chapterId: chapter.id,
      stepIndex: index,
      running: false,
      interrupted: false,
      waitingStep: step,
      waitSatisfied: satisfied || step.kind === 'suggest',
      messageKey: satisfied ? (STEP_DONE_COPY[step.key] ?? step.key) : step.key,
    })
    if (step.kind === 'suggest' && index === chapter.steps.length - 1) {
      callbacks.onChapterComplete(chapter.id)
    }
  }

  const runFrom = async (chapter: GuideChapter, startIndex: number): Promise<void> => {
    abortActive()
    const runController = new AbortController()
    controller = runController
    const { signal } = runController
    activeChapter = chapter

    let index = startIndex

    while (index < chapter.steps.length) {
      if (signal.aborted) return
      const step = chapter.steps[index]

      if (isWaitStep(step)) {
        if (controller === runController) controller = null
        enterWaitStep(chapter, index, step)
        return
      }

      emitState({
        ...state,
        mode: 'chapter',
        chapterId: chapter.id,
        stepIndex: index,
        running: true,
        interrupted: false,
        waitingStep: null,
        waitSatisfied: false,
      })

      if (step.kind === 'replace') {
        callbacks.onSetText(step.text)
      } else if (step.kind === 'type') {
        let base = getText()
        if (step.ensureTerminated && base !== '$' && !base.endsWith(';')) {
          base = base + ';'
          callbacks.onSetText(base)
          if (signal.aborted) return
        }
        if (getReducedMotion()) {
          callbacks.onSetText(base + step.text)
        } else {
          for (let i = 1; i <= step.text.length; i += 1) {
            if (signal.aborted) return
            callbacks.onSetText(base + step.text.slice(0, i))
            await clock.delay(charDelayMs, signal)
            if (signal.aborted) return
          }
        }
      } else if (step.kind === 'execute') {
        callbacks.onSetText(getText() + ';')
        if (!getReducedMotion()) {
          await clock.delay(afterExecuteDelayMs, signal)
          if (signal.aborted) return
        }
      } else if (step.kind === 'openPanel') {
        callbacks.onOpenPanel(step.panel)
      } else if (step.kind === 'setAxis') {
        callbacks.onSetAxis(step.axis, step.value)
      } else if (step.kind === 'setFeature') {
        callbacks.onSetFeature(step.feature, step.value)
      } else if (step.kind === 'message') {
        emitState({ ...state, messageKey: step.key })
      }

      index += 1
    }

    if (signal.aborted) return
    if (controller === runController) controller = null
    callbacks.onChapterComplete(chapter.id)
    emitState({
      mode: 'chapter',
      chapterId: chapter.id,
      stepIndex: Math.max(0, chapter.steps.length - 1),
      running: false,
      interrupted: false,
      waitingStep: null,
      waitSatisfied: true,
      messageKey: state.messageKey,
    })
  }

  const findNextStepAfterInterrupt = (chapter: GuideChapter, fromIndex: number): number => {
    for (let i = fromIndex + 1; i < chapter.steps.length; i += 1) {
      if (isWaitStep(chapter.steps[i])) return i
    }
    return fromIndex + 1
  }

  return {
    getState: () => state,

    runIntro: async () => {
      abortActive()
      const runController = new AbortController()
      controller = runController
      const { signal } = runController
      activeChapter = null

      emitState({
        mode: 'intro',
        chapterId: null,
        stepIndex: 0,
        running: true,
        interrupted: false,
        waitingStep: null,
        waitSatisfied: false,
        messageKey: 'intro.hint',
      })

      if (getReducedMotion()) {
        callbacks.onIntroDisplay(INTRO_TEXT)
        await clock.delay(reducedIntroHoldMs, signal)
        if (signal.aborted) return
      } else {
        for (let i = 1; i <= INTRO_TEXT.length; i += 1) {
          if (signal.aborted) return
          callbacks.onIntroDisplay(INTRO_TEXT.slice(0, i))
          await clock.delay(charDelayMs, signal)
          if (signal.aborted) return
        }
        await clock.delay(introHoldMs, signal)
        if (signal.aborted) return
      }

      if (controller === runController) controller = null
      callbacks.onIntroDisplay(null)
      callbacks.onIntroComplete()
    },

    startChapter: async (chapter, fromStepIndex = 0) => {
      callbacks.onIntroDisplay(null)
      await runFrom(chapter, Math.max(0, Math.min(fromStepIndex, chapter.steps.length - 1)))
    },

    restoreChapterWait: (chapter, stepIndex, satisfied) => {
      abortActive()
      callbacks.onIntroDisplay(null)
      activeChapter = chapter
      const clamped = Math.max(0, Math.min(stepIndex, chapter.steps.length - 1))
      const step = chapter.steps[clamped]
      if (isWaitStep(step)) {
        const tool = chapter.steps.slice(0, clamped).findLast((item) => item.kind === 'openPanel')
        if (tool && step.kind !== 'suggest') callbacks.onOpenPanel(tool.panel)
        enterWaitStep(chapter, clamped, step, satisfied)
      } else {
        emitState({
          mode: 'chapter',
          chapterId: chapter.id,
          stepIndex: clamped,
          running: false,
          interrupted: true,
          waitingStep: null,
          waitSatisfied: false,
          messageKey: 'guide.paused',
        })
      }
    },

    handleUserEvent: (event) => {
      if (state.mode === 'intro' && state.running) {
        if (event.kind === 'edit' || event.kind === 'execute') {
          abortIntro()
        }
        return
      }

      if (state.mode !== 'chapter' || !activeChapter) return

      if (state.running) {
        if (event.kind === 'edit' || event.kind === 'execute') {
          interruptChapter()
        }
        return
      }

      const wait = state.waitingStep
      if (!wait) return

      if (wait.kind === 'awaitExecute') {
        const executed =
          event.kind === 'execute' ||
          (event.kind === 'edit' && countCompletedCommands(event.text) > baselineCommandCount)
        if (executed) {
          void runFrom(activeChapter, state.stepIndex + 1)
        }
      } else if (wait.kind === 'awaitAxis') {
        if (
          event.kind === 'axis' &&
          axisTags(wait.axis).includes(event.axis) &&
          matchesAxisWait(wait, event.value, baselineAxes[event.axis] ?? 0)
        ) {
          if (wait.hold) {
            if (!state.waitSatisfied) {
              emitState({
                ...state,
                waitSatisfied: true,
                messageKey: STEP_DONE_COPY[wait.key] ?? wait.key,
              })
              if (state.stepIndex === activeChapter.steps.length - 1) {
                callbacks.onChapterComplete(activeChapter.id)
              }
            }
          } else {
            void runFrom(activeChapter, state.stepIndex + 1)
          }
        }
      } else if (wait.kind === 'awaitFeature') {
        if (
          event.kind === 'feature' &&
          event.feature === wait.feature &&
          event.value === wait.expected
        ) {
          void runFrom(activeChapter, state.stepIndex + 1)
        }
      } else if (wait.kind === 'awaitAction') {
        if (event.kind === 'action' && event.action === wait.action) {
          void runFrom(activeChapter, state.stepIndex + 1)
        }
      } else if (wait.kind === 'awaitEdit') {
        if (event.kind === 'edit' || event.kind === 'execute') {
          const matched =
            wait.match === 'contains' && wait.token !== undefined
              ? event.text.includes(wait.token)
              : event.text !== baselineText
          if (matched && !state.waitSatisfied) {
            emitState({
              ...state,
              waitSatisfied: true,
              messageKey: STEP_DONE_COPY[wait.key] ?? wait.key,
            })
          }
        }
      }
    },

    advance: () => {
      if (state.mode !== 'chapter' || !activeChapter) return 'noop'
      if (state.running) {
        abortActive()
      }
      const nextIndex = state.interrupted
        ? findNextStepAfterInterrupt(activeChapter, state.stepIndex)
        : state.stepIndex + 1

      if (nextIndex >= activeChapter.steps.length) {
        callbacks.onChapterComplete(activeChapter.id)
        return 'chapterEnd'
      }
      void runFrom(activeChapter, nextIndex)
      return 'continued'
    },

    pause: () => {
      if (state.mode === 'intro' && state.running) {
        abortIntro()
        return
      }
      if (state.mode === 'chapter' && state.running) {
        interruptChapter()
      }
    },

    stop: () => {
      activeChapter = null
      abortIntro()
    },
  }
}
