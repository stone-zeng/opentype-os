import { AXIS_META } from '../data/controls'
import {
  DEFAULT_VIDEO_SPEC,
  VIDEO_SPECS,
  VIDEO_TICK_MS,
  type VideoSpec,
  type VideoSpeed,
} from '../data/videos'
import { clampAxisValue } from './controls'
import { commandSegments } from './edit'

export function detectVideoSpec(text: string): VideoSpec {
  const segments = commandSegments(text)
  for (let i = segments.length - 2; i >= 0; i -= 1) {
    const seg = segments[i]
    const cmd = text.slice(seg.start, seg.end).trim()
    const match = /^play\s+(\S+)$/.exec(cmd)
    if (!match) continue
    const clip = match[1]
    if (clip === 'naiwa') return VIDEO_SPECS.naiwa
    if (clip === 'bad-apple') return VIDEO_SPECS['bad-apple']
    return DEFAULT_VIDEO_SPEC
  }
  return DEFAULT_VIDEO_SPEC
}

export function computeTimeDelta(
  durationSec: number,
  elapsedMs: number,
  speed: VideoSpeed,
): number {
  const durationMs = Math.max(100, durationSec * 1000)
  return (elapsedMs / durationMs) * AXIS_META.TIME.max * speed
}

export function advanceVideoTime(
  current: number,
  delta: number,
  loop: boolean,
): { value: number; reachedEnd: boolean } {
  const max = AXIS_META.TIME.max
  const next = current + delta
  if (next >= max) {
    if (loop) {
      return { value: clampAxisValue('TIME', next % max), reachedEnd: false }
    }
    return { value: max, reachedEnd: true }
  }
  return { value: clampAxisValue('TIME', next), reachedEnd: false }
}

export interface VideoClock {
  setInterval: (fn: () => void, ms: number) => number
  clearInterval: (id: number) => void
  now: () => number
}

export interface VideoPlaybackController {
  play: () => void
  pause: () => void
  dispose: () => void
  isPlaying: () => boolean
}

export function createVideoPlaybackController(options: {
  getTime: () => number
  getDurationSec: () => number
  getSpeed: () => VideoSpeed
  getLoop: () => boolean
  onCommitTime: (value: number) => void
  onPlayingChange: (playing: boolean) => void
  clock?: VideoClock
  tickMs?: number
}): VideoPlaybackController {
  const clock: VideoClock = options.clock ?? {
    setInterval: (fn, ms) => window.setInterval(fn, ms),
    clearInterval: (id) => window.clearInterval(id),
    now: () => performance.now(),
  }
  const tickMs = options.tickMs ?? VIDEO_TICK_MS

  let timer: number | undefined
  let lastTickAt = 0

  const stop = (notify: boolean) => {
    if (timer === undefined) return
    clock.clearInterval(timer)
    timer = undefined
    if (notify) options.onPlayingChange(false)
  }

  return {
    play: () => {
      if (timer !== undefined) return
      if (options.getTime() >= AXIS_META.TIME.max) {
        options.onCommitTime(0)
      }
      lastTickAt = clock.now()
      options.onPlayingChange(true)
      timer = clock.setInterval(() => {
        const now = clock.now()
        const elapsed = Math.max(0, Math.min(now - lastTickAt, 1000))
        lastTickAt = now
        const delta = computeTimeDelta(options.getDurationSec(), elapsed, options.getSpeed())
        const next = advanceVideoTime(options.getTime(), delta, options.getLoop())
        options.onCommitTime(next.value)
        if (next.reachedEnd) {
          stop(true)
        }
      }, tickMs)
    },
    pause: () => stop(true),
    dispose: () => stop(false),
    isPlaying: () => timer !== undefined,
  }
}
