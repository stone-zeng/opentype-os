import { describe, expect, it, vi } from 'vite-plus/test'
import { DEFAULT_VIDEO_SPEC, VIDEO_SPECS, VIDEO_TICK_MS, type VideoSpeed } from '../data/videos'
import {
  advanceVideoTime,
  computeTimeDelta,
  createVideoPlaybackController,
  detectVideoSpec,
  type VideoClock,
} from './video'

function createFakeIntervalClock() {
  let now = 0
  let nextId = 1
  const intervals = new Map<number, { fn: () => void; ms: number; nextAt: number }>()

  const clock: VideoClock = {
    setInterval: (fn, ms) => {
      const id = nextId++
      intervals.set(id, { fn, ms, nextAt: now + ms })
      return id
    },
    clearInterval: (id) => {
      intervals.delete(id)
    },
    now: () => now,
  }

  const advanceBy = (ms: number) => {
    const target = now + ms
    while (true) {
      let earliest: { id: number; entry: { fn: () => void; ms: number; nextAt: number } } | null =
        null
      for (const [id, entry] of intervals.entries()) {
        if (entry.nextAt <= target && (!earliest || entry.nextAt < earliest.entry.nextAt)) {
          earliest = { id, entry }
        }
      }
      if (!earliest) break
      now = earliest.entry.nextAt
      earliest.entry.nextAt += earliest.entry.ms
      earliest.entry.fn()
    }
    now = target
  }

  return { clock, advanceBy, activeCount: () => intervals.size }
}

describe('detectVideoSpec', () => {
  it('matches known completed play commands', () => {
    expect(detectVideoSpec('$play naiwa;')).toEqual(VIDEO_SPECS.naiwa)
    expect(detectVideoSpec('$play bad-apple;')).toEqual(VIDEO_SPECS['bad-apple'])
    expect(detectVideoSpec('$play naiwa;play bad-apple;')).toEqual(VIDEO_SPECS['bad-apple'])
  })

  it('falls back to default spec for unknown, incomplete, or later non-video clips', () => {
    expect(detectVideoSpec('$play naiwa')).toEqual(DEFAULT_VIDEO_SPEC)
    expect(detectVideoSpec('$play pixel;')).toEqual(DEFAULT_VIDEO_SPEC)
    expect(detectVideoSpec('$play naiwa;play vector;')).toEqual(DEFAULT_VIDEO_SPEC)
    expect(detectVideoSpec('$chrome nope.xyz;')).toEqual(DEFAULT_VIDEO_SPEC)
  })
})

describe('advanceVideoTime and computeTimeDelta', () => {
  it('computes accurate deltas for naiwa, bad-apple, and speed multipliers', () => {
    expect(computeTimeDelta(15.4, 1540, 1)).toBeCloseTo(100, 5)
    expect(computeTimeDelta(15.4, 1540, 2)).toBeCloseTo(200, 5)
    expect(computeTimeDelta(219.1, 100, 1)).toBeCloseTo(0.4564, 3)
  })

  it('stops at 1000 without loop and wraps with loop', () => {
    expect(advanceVideoTime(995, 10, false)).toEqual({ value: 1000, reachedEnd: true })
    expect(advanceVideoTime(995, 10, true)).toEqual({ value: 5, reachedEnd: false })
  })
})

describe('createVideoPlaybackController', () => {
  it('throttles TIME commits strictly to 10fps (10 commits per second)', () => {
    const fakeClock = createFakeIntervalClock()
    let time = 0
    const commits: number[] = []
    const onPlayingChange = vi.fn()

    const controller = createVideoPlaybackController({
      getTime: () => time,
      getDurationSec: () => VIDEO_SPECS.naiwa.durationSec,
      getSpeed: () => 1,
      getLoop: () => false,
      onCommitTime: (value) => {
        time = value
        commits.push(value)
      },
      onPlayingChange,
      clock: fakeClock.clock,
      tickMs: VIDEO_TICK_MS,
    })

    controller.play()
    expect(controller.isPlaying()).toBe(true)
    expect(onPlayingChange).toHaveBeenLastCalledWith(true)

    fakeClock.advanceBy(1000)
    expect(commits).toHaveLength(10)
    expect(time).toBeCloseTo((1000 / 15400) * 1000, 1)

    controller.pause()
    expect(controller.isPlaying()).toBe(false)
    expect(onPlayingChange).toHaveBeenLastCalledWith(false)
    fakeClock.advanceBy(500)
    expect(commits).toHaveLength(10)
  })

  it('supports 2x speed, auto-stop at end, replay from end, and loop', () => {
    const fakeClock = createFakeIntervalClock()
    let time = 980
    let speed: VideoSpeed = 2
    let loop = false
    const onPlayingChange = vi.fn()

    const controller = createVideoPlaybackController({
      getTime: () => time,
      getDurationSec: () => DEFAULT_VIDEO_SPEC.durationSec,
      getSpeed: () => speed,
      getLoop: () => loop,
      onCommitTime: (value) => {
        time = value
      },
      onPlayingChange,
      clock: fakeClock.clock,
    })

    controller.play()
    fakeClock.advanceBy(300)
    expect(time).toBe(1000)
    expect(controller.isPlaying()).toBe(false)

    // Replay from 1000 resets to 0 first
    loop = true
    speed = 1
    controller.play()
    expect(time).toBeLessThan(10)
    fakeClock.advanceBy(200)
    expect(time).toBeGreaterThan(10)

    controller.dispose()
    expect(fakeClock.activeCount()).toBe(0)
  })
})
