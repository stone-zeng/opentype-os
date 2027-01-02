export const OS_FONT_FAMILY = 'OpenType OS Color'
export const OS_FONT_DESCRIPTOR = '16px "OpenType OS Color"'
export const OS_FONT_SAMPLE_TEXT = '$echo'
export const OS_FONT_SIZE_LABEL = '4.4 MB'
export const FONT_SLOW_TIMEOUT_MS = 8_000

export type FontLoadStatus = 'loading' | 'slow' | 'ready' | 'error'

export interface FontFaceLike {
  readonly family?: string
  readonly status?: string
  load?: () => Promise<unknown>
}

export interface FontSetLike {
  load: (font: string, text?: string) => Promise<ReadonlyArray<FontFaceLike>>
  [Symbol.iterator]?: () => Iterator<FontFaceLike>
}

export interface TimerClock {
  setTimeout: (fn: () => void, ms: number) => number
  clearTimeout: (id: number) => void
}

export interface FontLoaderController {
  start: () => void
  retry: () => void
  dispose: () => void
}

function normalizeFamily(family?: string): string {
  return (family ?? '').trim().replace(/^['"]|['"]$/g, '')
}

function getMatchingFaces(fonts: FontSetLike): FontFaceLike[] {
  const iter = fonts[Symbol.iterator]
  if (typeof iter !== 'function') return []
  const matches: FontFaceLike[] = []
  for (const face of fonts as Iterable<FontFaceLike>) {
    if (normalizeFamily(face.family) === OS_FONT_FAMILY) {
      matches.push(face)
    }
  }
  return matches
}

function hasLoadedFace(faces: ReadonlyArray<FontFaceLike>): boolean {
  return faces.some((face) => face.status === 'loaded')
}

export function createFontLoaderController(options: {
  fonts: FontSetLike
  onStatus: (status: FontLoadStatus) => void
  clock?: TimerClock
  slowTimeoutMs?: number
}): FontLoaderController {
  const { fonts, onStatus, slowTimeoutMs = FONT_SLOW_TIMEOUT_MS } = options
  const clock: TimerClock = options.clock ?? {
    setTimeout: (fn, ms) => window.setTimeout(fn, ms),
    clearTimeout: (id) => window.clearTimeout(id),
  }

  let disposed = false
  let attemptId = 0
  let slowTimer: number | undefined

  const clearSlowTimer = () => {
    if (slowTimer === undefined) return
    clock.clearTimeout(slowTimer)
    slowTimer = undefined
  }

  const runAttempt = (isRetry: boolean) => {
    if (disposed) return

    const existing = getMatchingFaces(fonts)
    if (hasLoadedFace(existing)) {
      clearSlowTimer()
      onStatus('ready')
      return
    }

    clearSlowTimer()
    const currentAttempt = (attemptId += 1)
    onStatus('loading')

    slowTimer = clock.setTimeout(() => {
      slowTimer = undefined
      if (disposed || currentAttempt !== attemptId) return
      onStatus('slow')
    }, slowTimeoutMs)

    const retryFacePromises = isRetry
      ? existing
          .filter(
            (face) =>
              (face.status === 'error' || face.status === 'unloaded') &&
              typeof face.load === 'function',
          )
          .map((face) =>
            Promise.resolve()
              .then(() => face.load?.())
              .catch(() => undefined),
          )
      : []

    void Promise.all([
      ...retryFacePromises,
      fonts.load(OS_FONT_DESCRIPTOR, OS_FONT_SAMPLE_TEXT),
    ]).then(
      (results) => {
        if (disposed || currentAttempt !== attemptId) return
        clearSlowTimer()
        const loadedFaces = results[results.length - 1] as ReadonlyArray<FontFaceLike>
        const loaded = hasLoadedFace(loadedFaces) || hasLoadedFace(getMatchingFaces(fonts))
        onStatus(loaded ? 'ready' : 'error')
      },
      () => {
        if (disposed || currentAttempt !== attemptId) return
        clearSlowTimer()
        onStatus('error')
      },
    )
  }

  return {
    start: () => runAttempt(false),
    retry: () => runAttempt(true),
    dispose: () => {
      disposed = true
      attemptId += 1
      clearSlowTimer()
    },
  }
}
