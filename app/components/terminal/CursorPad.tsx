import { onSettled } from 'solid-js'
import { AXIS_META } from '../../data/controls'
import { clampAxisValue } from '../../terminal/controls'
import { MinusIcon, PlusIcon } from '../icons'

interface CursorPadProps {
  x: number
  y: number
  onChange: (x: number, y: number) => void
}

export function CursorPad(props: CursorPadProps) {
  const curX = AXIS_META.CURX
  const curY = AXIS_META.CURY

  let padEl!: HTMLDivElement
  let dragging = false
  let frameId: number | undefined
  let pendingPoint: { x: number; y: number } | null = null

  const flushPending = () => {
    frameId = undefined
    if (!pendingPoint) return
    const next = pendingPoint
    pendingPoint = null
    props.onChange(next.x, next.y)
  }

  const cancelPending = () => {
    if (frameId === undefined) return
    cancelAnimationFrame(frameId)
    frameId = undefined
  }

  const readPoint = (event: PointerEvent): { x: number; y: number } => {
    const rect = padEl.getBoundingClientRect()
    const nx =
      rect.width > 0 ? Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width)) : 0.5
    const ny =
      rect.height > 0 ? Math.min(1, Math.max(0, (event.clientY - rect.top) / rect.height)) : 0.5
    return {
      x: clampAxisValue('CURX', nx * curX.max),
      y: clampAxisValue('CURY', (1 - ny) * curY.max),
    }
  }

  const schedulePoint = (point: { x: number; y: number }) => {
    pendingPoint = point
    if (frameId !== undefined) return
    frameId = requestAnimationFrame(flushPending)
  }

  const handlePointerDown = (event: PointerEvent) => {
    if (event.button !== 0) return
    event.preventDefault()
    dragging = true
    padEl.setPointerCapture(event.pointerId)
    padEl.focus({ preventScroll: true })
    const point = readPoint(event)
    cancelPending()
    pendingPoint = null
    props.onChange(point.x, point.y)
  }

  const handlePointerMove = (event: PointerEvent) => {
    if (!dragging) return
    schedulePoint(readPoint(event))
  }

  const finishDrag = (event: PointerEvent) => {
    if (!dragging) return
    dragging = false
    if (padEl.hasPointerCapture(event.pointerId)) {
      padEl.releasePointerCapture(event.pointerId)
    }
    const point = readPoint(event)
    cancelPending()
    pendingPoint = null
    props.onChange(point.x, point.y)
  }

  const handleKeyDown = (event: KeyboardEvent) => {
    const step = event.shiftKey ? 10 : 1
    if (event.key === 'ArrowLeft') {
      event.preventDefault()
      props.onChange(clampAxisValue('CURX', props.x - step), props.y)
    } else if (event.key === 'ArrowRight') {
      event.preventDefault()
      props.onChange(clampAxisValue('CURX', props.x + step), props.y)
    } else if (event.key === 'ArrowUp') {
      event.preventDefault()
      props.onChange(props.x, clampAxisValue('CURY', props.y + step))
    } else if (event.key === 'ArrowDown') {
      event.preventDefault()
      props.onChange(props.x, clampAxisValue('CURY', props.y - step))
    } else if (event.key === 'Home') {
      event.preventDefault()
      props.onChange(curX.defaultValue, curY.defaultValue)
    }
  }

  onSettled(() => () => {
    cancelPending()
    pendingPoint = null
  })

  return (
    <div class="flex w-full items-center gap-3">
      <div
        ref={(el) => (padEl = el)}
        tabindex={0}
        role="application"
        aria-label="Cursor X and Y pad"
        aria-valuetext={`${props.x}, ${props.y}`}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={finishDrag}
        onPointerCancel={finishDrag}
        onKeyDown={handleKeyDown}
        class="border-edge bg-canvas relative size-20 shrink-0 cursor-crosshair touch-none rounded border select-none sm:size-24"
      >
        <span
          class="bg-edge pointer-events-none absolute inset-x-0 top-1/2 h-px"
          aria-hidden="true"
        />
        <span
          class="bg-edge pointer-events-none absolute inset-y-0 left-1/2 w-px"
          aria-hidden="true"
        />
        <span
          class="bg-accent ring-canvas pointer-events-none absolute size-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full ring-2"
          style={{
            left: `${(props.x / curX.max) * 100}%`,
            top: `${((curY.max - props.y) / curY.max) * 100}%`,
          }}
          aria-hidden="true"
        />
      </div>

      <div class="flex min-w-0 flex-1 flex-col gap-1">
        <div class="flex items-center gap-1 sm:gap-2">
          <label for="axis-curx" title="Cursor X" class="text-fg shrink-0">
            CURX <span class="text-accent inline-block w-[3ch] text-right">{props.x}</span>
          </label>
          <button
            type="button"
            class="bar-button"
            disabled={props.x === curX.min}
            onClick={() => props.onChange(clampAxisValue('CURX', props.x - 1), props.y)}
            aria-label="Decrease cursor X"
          >
            <MinusIcon class="size-3.5" />
          </button>
          <input
            id="axis-curx"
            type="range"
            min={curX.min}
            max={curX.max}
            step={curX.step}
            value={props.x}
            aria-label="Cursor X (CURX)"
            onInput={(event) =>
              props.onChange(clampAxisValue('CURX', event.currentTarget.valueAsNumber), props.y)
            }
            class="bar-range h-7 w-0 min-w-0 flex-1 cursor-pointer rounded-sm focus-visible:outline-1"
          />
          <button
            type="button"
            class="bar-button"
            disabled={props.x === curX.max}
            onClick={() => props.onChange(clampAxisValue('CURX', props.x + 1), props.y)}
            aria-label="Increase cursor X"
          >
            <PlusIcon class="size-3.5" />
          </button>
        </div>

        <div class="flex items-center gap-1 sm:gap-2">
          <label for="axis-cury" title="Cursor Y" class="text-fg shrink-0">
            CURY <span class="text-accent inline-block w-[3ch] text-right">{props.y}</span>
          </label>
          <button
            type="button"
            class="bar-button"
            disabled={props.y === curY.min}
            onClick={() => props.onChange(props.x, clampAxisValue('CURY', props.y - 1))}
            aria-label="Decrease cursor Y"
          >
            <MinusIcon class="size-3.5" />
          </button>
          <input
            id="axis-cury"
            type="range"
            min={curY.min}
            max={curY.max}
            step={curY.step}
            value={props.y}
            aria-label="Cursor Y (CURY)"
            onInput={(event) =>
              props.onChange(props.x, clampAxisValue('CURY', event.currentTarget.valueAsNumber))
            }
            class="bar-range h-7 w-0 min-w-0 flex-1 cursor-pointer rounded-sm focus-visible:outline-1"
          />
          <button
            type="button"
            class="bar-button"
            disabled={props.y === curY.max}
            onClick={() => props.onChange(props.x, clampAxisValue('CURY', props.y + 1))}
            aria-label="Increase cursor Y"
          >
            <PlusIcon class="size-3.5" />
          </button>
        </div>
      </div>
    </div>
  )
}
