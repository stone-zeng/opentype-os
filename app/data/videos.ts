export const VIDEO_FPS = 10
export const VIDEO_TICK_MS = 1000 / VIDEO_FPS
export const VIDEO_SPEEDS = [1, 2] as const

export type VideoSpeed = (typeof VIDEO_SPEEDS)[number]

export interface VideoSpec {
  readonly id: string
  readonly label: string
  readonly frames: number
  readonly durationSec: number
}

export const VIDEO_SPECS: Readonly<Record<'naiwa' | 'bad-apple', VideoSpec>> = {
  naiwa: {
    id: 'naiwa',
    label: 'Laughing Naiwa',
    frames: 154,
    durationSec: 15.4,
  },
  'bad-apple': {
    id: 'bad-apple',
    label: 'Bad Apple!!',
    frames: 2191,
    durationSec: 219.1,
  },
}

export const DEFAULT_VIDEO_SPEC: VideoSpec = {
  id: 'default',
  label: 'Timeline',
  frames: 150,
  durationSec: 15,
}
