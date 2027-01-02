import { describe, expect, it, vi } from 'vite-plus/test'
import { DEFAULT_AXES, cloneAxes } from '../data/controls'
import { GUIDE_CHAPTERS, INTRO_TEXT, getChapterById } from './chapters'
import {
  AFTER_EXECUTE_DELAY_MS,
  CHAR_DELAY_MS,
  INTRO_HOLD_MS,
  REDUCED_INTRO_HOLD_MS,
  createGuideRunner,
} from './runner'
import type { GuideClock, GuidePanel, GuideRunState } from './types'

function createFakeClock() {
  let now = 0
  const tasks: Array<{ at: number; resolve: () => void; cleanup: () => void }> = []

  const clock: GuideClock = {
    delay: (ms, signal) =>
      new Promise<void>((resolve) => {
        if (signal.aborted) {
          resolve()
          return
        }
        const task = {
          at: now + ms,
          resolve,
          cleanup: () => signal.removeEventListener('abort', onAbort),
        }
        const onAbort = () => {
          const idx = tasks.indexOf(task)
          if (idx !== -1) tasks.splice(idx, 1)
          resolve()
        }
        signal.addEventListener('abort', onAbort, { once: true })
        tasks.push(task)
      }),
  }

  const flushMicrotasks = async () => {
    for (let i = 0; i < 6; i += 1) {
      await Promise.resolve()
    }
  }

  const advanceBy = async (ms: number) => {
    const target = now + ms
    while (true) {
      tasks.sort((a, b) => a.at - b.at)
      const next = tasks[0]
      if (!next || next.at > target) break
      tasks.shift()
      now = next.at
      next.cleanup()
      next.resolve()
      await flushMicrotasks()
    }
    now = target
    await flushMicrotasks()
  }

  return { clock, advanceBy, flushMicrotasks }
}

function createHarness(options?: { reducedMotion?: boolean }) {
  const fakeClock = createFakeClock()
  let text = '$'
  const axes = cloneAxes(DEFAULT_AXES)
  const openedPanels: GuidePanel[] = []
  const introFrames: Array<string | null> = []
  const states: GuideRunState[] = []
  const onIntroComplete = vi.fn()
  const onChapterComplete = vi.fn()

  const runner = createGuideRunner({
    clock: fakeClock.clock,
    getReducedMotion: () => options?.reducedMotion ?? false,
    getText: () => text,
    getAxes: () => axes,
    callbacks: {
      onStateChange: (s) => states.push({ ...s }),
      onIntroDisplay: (value) => introFrames.push(value),
      onSetText: (value) => {
        text = value
      },
      onOpenPanel: (panel) => openedPanels.push(panel),
      onSetAxis: (axis, value) => {
        axes[axis] = value
      },
      onSetFeature: () => undefined,
      onIntroComplete,
      onChapterComplete,
    },
  })

  return {
    runner,
    fakeClock,
    getText: () => text,
    setText: (value: string) => {
      text = value
    },
    setAxis: (axis: 'HIST' | 'STEP', value: number) => {
      axes[axis] = value
      runner.handleUserEvent({ kind: 'axis', axis, value })
    },
    openedPanels,
    introFrames,
    states,
    onIntroComplete,
    onChapterComplete,
  }
}

describe('guide runner intro flow', () => {
  it('types intro text and calls onIntroComplete after hold', async () => {
    const h = createHarness()
    const promise = h.runner.runIntro()
    await h.fakeClock.flushMicrotasks()

    expect(h.introFrames[0]).toBe('T')
    expect(h.onIntroComplete).not.toHaveBeenCalled()

    await h.fakeClock.advanceBy(INTRO_TEXT.length * CHAR_DELAY_MS + INTRO_HOLD_MS)
    await promise

    expect(h.introFrames.at(-2)).toBe(INTRO_TEXT)
    expect(h.introFrames.at(-1)).toBeNull()
    expect(h.onIntroComplete).toHaveBeenCalledTimes(1)
  })

  it('shows full intro immediately under reduced motion', async () => {
    const h = createHarness({ reducedMotion: true })
    const promise = h.runner.runIntro()
    await h.fakeClock.flushMicrotasks()

    expect(h.introFrames).toEqual([INTRO_TEXT])
    await h.fakeClock.advanceBy(REDUCED_INTRO_HOLD_MS)
    await promise

    expect(h.introFrames).toEqual([INTRO_TEXT, null])
    expect(h.onIntroComplete).toHaveBeenCalledTimes(1)
  })

  it('aborts intro cleanly on user input without late writes', async () => {
    const h = createHarness()
    const promise = h.runner.runIntro()
    await h.fakeClock.advanceBy(CHAR_DELAY_MS * 3)

    h.runner.handleUserEvent({ kind: 'edit', text: '$h' })
    await promise
    const framesAfterAbort = h.introFrames.length
    expect(h.introFrames.at(-1)).toBeNull()
    expect(h.runner.getState().mode).toBe('idle')

    await h.fakeClock.advanceBy(INTRO_TEXT.length * CHAR_DELAY_MS + INTRO_HOLD_MS * 2)
    expect(h.introFrames.length).toBe(framesAfterAbort)
    expect(h.onIntroComplete).not.toHaveBeenCalled()
  })
})

describe('guide runner chapters 01–02', () => {
  it('completes chapter 01 while preserving user edit and terminating before calc', async () => {
    const h = createHarness()
    const ch01 = getChapterById('ch01')!

    const startPromise = h.runner.startChapter(ch01)
    await h.fakeClock.advanceBy('echo hello'.length * CHAR_DELAY_MS + 10)
    await startPromise

    expect(h.getText()).toBe('$echo hello')
    expect(h.runner.getState().waitingStep?.kind).toBe('awaitExecute')

    h.setText('$echo hello;')
    h.runner.handleUserEvent({ kind: 'execute', text: h.getText() })
    await h.fakeClock.flushMicrotasks()
    expect(h.runner.getState().waitingStep?.kind).toBe('awaitEdit')

    // User changes hello -> world and removes trailing semicolon
    h.setText('$echo world')
    h.runner.handleUserEvent({ kind: 'edit', text: h.getText() })
    expect(h.runner.getState().waitSatisfied).toBe(true)
    expect(h.runner.getState().messageKey).toBe('ch01.editHelloDone')
    expect(h.runner.getState().waitingStep?.kind).toBe('awaitEdit')

    expect(h.runner.advance()).toBe('continued')
    await h.fakeClock.advanceBy('calc 3 + 2'.length * CHAR_DELAY_MS + 10)

    // Preserved user's text and inserted ';' before calc
    expect(h.getText()).toBe('$echo world;calc 3 + 2')
    expect(h.runner.getState().waitingStep?.kind).toBe('awaitExecute')

    h.setText('$echo world;calc 3 + 2;')
    h.runner.handleUserEvent({ kind: 'execute', text: h.getText() })
    await h.fakeClock.flushMicrotasks()

    expect(h.runner.getState().waitingStep?.kind).toBe('suggest')
    expect(h.onChapterComplete).toHaveBeenCalledWith('ch01')
  })

  it('completes chapter 02 with playback panel, HIST rewind/restore, source bar, and edit', async () => {
    const h = createHarness()
    const ch02 = getChapterById('ch02')!

    const startPromise = h.runner.startChapter(ch02)
    await h.fakeClock.advanceBy(
      ('write f hi'.length + 'cat f'.length) * CHAR_DELAY_MS + AFTER_EXECUTE_DELAY_MS * 2 + 50,
    )
    await startPromise

    expect(h.getText()).toBe('$write f hi;cat f;')
    expect(h.openedPanels).toEqual(['playback'])
    expect(h.runner.getState().waitingStep?.kind).toBe('awaitAxis')

    h.setAxis('HIST', 1)
    await h.fakeClock.flushMicrotasks()
    expect(h.runner.getState().messageKey).toBe('ch02.restore')

    h.setAxis('HIST', 33)
    await h.fakeClock.flushMicrotasks()
    expect(h.openedPanels).toEqual(['playback', 'source'])
    expect(h.runner.getState().waitingStep?.kind).toBe('awaitEdit')

    h.setText('$write f wow;cat f;')
    h.runner.handleUserEvent({ kind: 'edit', text: h.getText() })
    expect(h.runner.getState().waitSatisfied).toBe(true)
    expect(h.runner.getState().messageKey).toBe('ch02.editFirstDone')

    expect(h.runner.advance()).toBe('continued')
    await h.fakeClock.flushMicrotasks()
    expect(h.runner.getState().waitingStep?.kind).toBe('suggest')
    expect(h.onChapterComplete).toHaveBeenCalledWith('ch02')
  })
})

describe('guide tools', () => {
  it('restores the matching tool with the saved step, without replaying commands', () => {
    const h = createHarness()
    const chapter = getChapterById('ch02')!
    const draft = '$write f edited;cat f;'
    h.setText(draft)
    for (const key of ['ch02.restore', 'ch02.editFirst', 'ch02.done']) {
      const index = chapter.steps.findIndex((step) => 'key' in step && step.key === key)
      h.runner.restoreChapterWait(chapter, index)
      expect(h.runner.getState().messageKey).toBe(key)
    }
    expect(h.openedPanels).toEqual(['playback', 'source'])
    expect(h.getText()).toBe(draft)
    const edit = chapter.steps.findIndex((step) => step.kind === 'awaitEdit')
    h.runner.restoreChapterWait(chapter, edit, true)
    expect(h.runner.getState().waitSatisfied).toBe(true)
    expect(h.runner.getState().messageKey).toBe('ch02.editFirstDone')
  })
})

describe('guide runner race conditions', () => {
  it('prevents stale chapter timers from writing after switching chapters', async () => {
    const h = createHarness()
    const [ch01, ch02] = GUIDE_CHAPTERS

    const p1 = h.runner.startChapter(ch01)
    await h.fakeClock.advanceBy(CHAR_DELAY_MS * 3)
    expect(h.getText()).toBe('$echo')

    const p2 = h.runner.startChapter(ch02)
    await h.fakeClock.advanceBy(CHAR_DELAY_MS * 2)
    expect(h.getText()).toBe('$wri')

    await h.fakeClock.advanceBy(1500)
    await Promise.all([p1, p2])

    expect(h.getText()).toBe('$write f hi;cat f;')
    expect(h.runner.getState().chapterId).toBe('ch02')
  })

  it('keeps already-typed characters and never resumes after user interruption', async () => {
    const h = createHarness()
    const ch01 = getChapterById('ch01')!

    const promise = h.runner.startChapter(ch01)
    await h.fakeClock.advanceBy(CHAR_DELAY_MS * 3)
    const snapshot = h.getText()
    expect(snapshot).toBe('$echo')

    h.runner.handleUserEvent({ kind: 'edit', text: snapshot + '!' })
    await promise

    expect(h.runner.getState().interrupted).toBe(true)
    expect(h.runner.getState().running).toBe(false)
    expect(h.runner.getState().messageKey).toBe('guide.paused')

    await h.fakeClock.advanceBy(1000)
    expect(h.getText()).toBe(snapshot)
  })

  it('aborts running auto-typing when paused (e.g. tab hidden)', async () => {
    const h = createHarness()
    const ch01 = getChapterById('ch01')!

    const promise = h.runner.startChapter(ch01)
    await h.fakeClock.advanceBy(CHAR_DELAY_MS * 2)
    const partial = h.getText()

    h.runner.pause()
    await promise

    expect(h.runner.getState().interrupted).toBe(true)
    expect(h.runner.getState().running).toBe(false)

    await h.fakeClock.advanceBy(1000)
    expect(h.getText()).toBe(partial)
  })
})
