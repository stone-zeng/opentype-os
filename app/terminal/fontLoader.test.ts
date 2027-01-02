import { describe, expect, it, vi } from 'vite-plus/test'
import {
  FONT_SLOW_TIMEOUT_MS,
  OS_FONT_DESCRIPTOR,
  OS_FONT_FAMILY,
  OS_FONT_SAMPLE_TEXT,
  createFontLoaderController,
  type FontFaceLike,
  type FontLoadStatus,
  type FontSetLike,
  type TimerClock,
} from './fontLoader'

function createFakeClock() {
  let nextId = 1
  const timers = new Map<number, { fn: () => void; ms: number }>()
  const clock: TimerClock = {
    setTimeout: (fn, ms) => {
      const id = nextId++
      timers.set(id, { fn, ms })
      return id
    },
    clearTimeout: (id) => {
      timers.delete(id)
    },
  }
  return {
    clock,
    pendingCount: () => timers.size,
    fireAll: () => {
      for (const [id, entry] of Array.from(timers.entries())) {
        timers.delete(id)
        entry.fn()
      }
    },
  }
}

function createDeferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

async function flushMicrotasks(): Promise<void> {
  await Promise.resolve()
  await Promise.resolve()
  await Promise.resolve()
}

describe('createFontLoaderController', () => {
  it('reports ready immediately when a matching face is already loaded', () => {
    const statuses: FontLoadStatus[] = []
    const loadSpy = vi.fn<FontSetLike['load']>()
    const faces: FontFaceLike[] = [{ family: `"${OS_FONT_FAMILY}"`, status: 'loaded' }]
    const fonts: FontSetLike = {
      load: loadSpy,
      [Symbol.iterator]: () => faces[Symbol.iterator](),
    }
    const fakeClock = createFakeClock()

    const controller = createFontLoaderController({
      fonts,
      onStatus: (s) => statuses.push(s),
      clock: fakeClock.clock,
    })
    controller.start()

    expect(statuses).toEqual(['ready'])
    expect(loadSpy).not.toHaveBeenCalled()
    expect(fakeClock.pendingCount()).toBe(0)
  })

  it('transitions loading -> slow -> ready when load exceeds threshold', async () => {
    const statuses: FontLoadStatus[] = []
    const deferred = createDeferred<ReadonlyArray<FontFaceLike>>()
    const loadSpy = vi.fn<FontSetLike['load']>().mockReturnValue(deferred.promise)
    const fonts: FontSetLike = { load: loadSpy }
    const fakeClock = createFakeClock()

    const controller = createFontLoaderController({
      fonts,
      onStatus: (s) => statuses.push(s),
      clock: fakeClock.clock,
      slowTimeoutMs: FONT_SLOW_TIMEOUT_MS,
    })
    controller.start()

    expect(loadSpy).toHaveBeenCalledWith(OS_FONT_DESCRIPTOR, OS_FONT_SAMPLE_TEXT)
    expect(statuses).toEqual(['loading'])

    fakeClock.fireAll()
    expect(statuses).toEqual(['loading', 'slow'])

    deferred.resolve([{ family: OS_FONT_FAMILY, status: 'loaded' }])
    await flushMicrotasks()
    expect(statuses).toEqual(['loading', 'slow', 'ready'])
  })

  it('transitions loading -> error -> retry -> ready and reloads error faces', async () => {
    const statuses: FontLoadStatus[] = []
    const faceReload = vi.fn(() => Promise.resolve())
    const faces: FontFaceLike[] = [{ family: OS_FONT_FAMILY, status: 'error', load: faceReload }]
    const first = createDeferred<ReadonlyArray<FontFaceLike>>()
    const second = createDeferred<ReadonlyArray<FontFaceLike>>()
    const loadSpy = vi
      .fn<FontSetLike['load']>()
      .mockReturnValueOnce(first.promise)
      .mockReturnValueOnce(second.promise)
    const fonts: FontSetLike = {
      load: loadSpy,
      [Symbol.iterator]: () => faces[Symbol.iterator](),
    }
    const fakeClock = createFakeClock()

    const controller = createFontLoaderController({
      fonts,
      onStatus: (s) => statuses.push(s),
      clock: fakeClock.clock,
    })
    controller.start()
    first.reject(new Error('network'))
    await flushMicrotasks()
    expect(statuses).toEqual(['loading', 'error'])

    controller.retry()
    expect(statuses).toEqual(['loading', 'error', 'loading'])
    await flushMicrotasks()
    expect(faceReload).toHaveBeenCalledTimes(1)

    second.resolve([{ family: OS_FONT_FAMILY, status: 'loaded' }])
    await flushMicrotasks()
    expect(statuses).toEqual(['loading', 'error', 'loading', 'ready'])
  })

  it('ignores stale attempt results after retry', async () => {
    const statuses: FontLoadStatus[] = []
    const first = createDeferred<ReadonlyArray<FontFaceLike>>()
    const second = createDeferred<ReadonlyArray<FontFaceLike>>()
    const loadSpy = vi
      .fn<FontSetLike['load']>()
      .mockReturnValueOnce(first.promise)
      .mockReturnValueOnce(second.promise)
    const fonts: FontSetLike = { load: loadSpy }
    const fakeClock = createFakeClock()

    const controller = createFontLoaderController({
      fonts,
      onStatus: (s) => statuses.push(s),
      clock: fakeClock.clock,
    })
    controller.start()
    controller.retry()

    first.reject(new Error('stale error'))
    await flushMicrotasks()
    expect(statuses).toEqual(['loading', 'loading'])

    second.resolve([{ family: OS_FONT_FAMILY, status: 'loaded' }])
    await flushMicrotasks()
    expect(statuses).toEqual(['loading', 'loading', 'ready'])
  })

  it('cancels timers and ignores late resolutions after dispose', async () => {
    const statuses: FontLoadStatus[] = []
    const deferred = createDeferred<ReadonlyArray<FontFaceLike>>()
    const fonts: FontSetLike = { load: () => deferred.promise }
    const fakeClock = createFakeClock()

    const controller = createFontLoaderController({
      fonts,
      onStatus: (s) => statuses.push(s),
      clock: fakeClock.clock,
    })
    controller.start()
    expect(fakeClock.pendingCount()).toBe(1)

    controller.dispose()
    expect(fakeClock.pendingCount()).toBe(0)

    deferred.resolve([{ family: OS_FONT_FAMILY, status: 'loaded' }])
    await flushMicrotasks()
    expect(statuses).toEqual(['loading'])
  })
})
