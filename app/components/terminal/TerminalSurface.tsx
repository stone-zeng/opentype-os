import type { JSX } from '@solidjs/web'
import { createEffect, createMemo, createSignal, onSettled, Show } from 'solid-js'
import { clampSelection, renderCaretText, type SelectionRange } from '../../terminal/edit'
import { OS_FONT_SIZE_LABEL, type FontLoadStatus } from '../../terminal/fontLoader'
import type { ResolvedLayout } from '../../terminal/layout'
import {
  ensurePromptOnElement,
  handlePromptKeyDown,
  insertSemicolonOnElement,
  readSelection,
} from './promptInput'

const BLINK_HALF_PERIOD_MS = 530

export interface TerminalSurfaceHandle {
  getText: () => string
  syncFromExternal: (value: string, start: number, end: number) => void
  syncSelection: (start: number, end: number) => void
  focus: () => void
  submitSemicolon: () => void
}

interface TerminalSurfaceProps {
  text: string
  selection: SelectionRange
  externalFocused?: boolean
  layout?: ResolvedLayout
  fontVariationSettings?: string
  displayOverride?: string | null
  fontStatus?: FontLoadStatus
  showLoadingOverlay?: boolean
  onRetryFont?: () => void
  onOpenSource?: () => void
  onCompositionStart?: () => void
  onChange: (value: string, selection: SelectionRange) => void
  onSelectionChange: (selection: SelectionRange) => void
  onReady?: (handle: TerminalSurfaceHandle | undefined) => void
}

export function TerminalSurface(props: TerminalSurfaceProps) {
  const [cursorHidden, setCursorHidden] = createSignal(false)
  const [selfFocused, setSelfFocused] = createSignal(false)
  const [reducedMotion, setReducedMotion] = createSignal(false)
  const [pageHidden, setPageHidden] = createSignal(false)
  const [blinkTick, setBlinkTick] = createSignal(0)

  let inputEl!: HTMLTextAreaElement
  let preferredCol: number | null = null
  let hasFocusedOnce = false
  let lastSelection: SelectionRange | null = null

  const hasActiveCaret = createMemo(() => selfFocused() || Boolean(props.externalFocused))
  const shouldBlink = createMemo(() => !reducedMotion() && !pageHidden())

  const displayText = createMemo(() => {
    if (props.displayOverride != null) return props.displayOverride
    return renderCaretText(props.text, props.selection.start, true)
  })

  const resetBlink = () => setBlinkTick((n) => n + 1)

  const getRestoredSelection = (): SelectionRange => {
    if (!hasFocusedOnce || !lastSelection) {
      hasFocusedOnce = true
      const end = inputEl.value.length
      lastSelection = { start: end, end }
      return lastSelection
    }
    return clampSelection(inputEl.value, lastSelection.start, lastSelection.end)
  }

  const notifySelection = () => {
    const range = readSelection(inputEl)
    lastSelection = range
    props.onSelectionChange(range)
    resetBlink()
  }

  const commitInput = (isComposing = false) => {
    preferredCol = null
    if (!isComposing) ensurePromptOnElement(inputEl)
    const range = readSelection(inputEl)
    lastSelection = range
    props.onChange(inputEl.value, range)
    resetBlink()
  }

  const handleKeyDown = (event: KeyboardEvent) => {
    handlePromptKeyDown({
      event,
      el: inputEl,
      preferredCol,
      setPreferredCol: (col) => (preferredCol = col),
      onCommit: () => commitInput(),
      onSelectionMove: notifySelection,
    })
  }

  const handleMouseDown = (event: MouseEvent) => {
    if (event.button !== 0) return
    preferredCol = null
    event.preventDefault()

    const target = getRestoredSelection()
    lastSelection = target
    if (document.activeElement !== inputEl) {
      inputEl.focus({ preventScroll: true })
    }
    inputEl.setSelectionRange(target.start, target.end)
    setSelfFocused(true)
    props.onSelectionChange(target)
    resetBlink()
  }

  const handleFocus = () => {
    const target = getRestoredSelection()
    lastSelection = target
    inputEl.setSelectionRange(target.start, target.end)
    setSelfFocused(true)
    props.onSelectionChange(target)
    resetBlink()
  }

  const handleBlur = () => {
    setSelfFocused(false)
  }

  const handle: TerminalSurfaceHandle = {
    getText: () => inputEl.value,
    syncFromExternal: (value, start, end) => {
      if (inputEl.value !== value) inputEl.value = value
      const range = clampSelection(value, start, end)
      lastSelection = range
      hasFocusedOnce = true
      if (document.activeElement === inputEl) {
        inputEl.setSelectionRange(range.start, range.end)
      }
    },
    syncSelection: (start, end) => {
      const range = clampSelection(inputEl.value, start, end)
      lastSelection = range
      hasFocusedOnce = true
      if (document.activeElement === inputEl) {
        inputEl.setSelectionRange(range.start, range.end)
      }
    },
    focus: () => {
      const target = getRestoredSelection()
      inputEl.focus({ preventScroll: true })
      inputEl.setSelectionRange(target.start, target.end)
      setSelfFocused(true)
      props.onSelectionChange(target)
      resetBlink()
    },
    submitSemicolon: () => {
      if (document.activeElement !== inputEl) {
        const target = getRestoredSelection()
        inputEl.focus({ preventScroll: true })
        inputEl.setSelectionRange(target.start, target.end)
      }
      insertSemicolonOnElement(inputEl)
      commitInput()
    },
  }

  createEffect(
    () => ({ active: shouldBlink(), tick: blinkTick(), caret: props.selection.start }),
    ({ active }) => {
      setCursorHidden(false)
      if (!active) return
      const timer = window.setInterval(
        () => setCursorHidden((hidden) => !hidden),
        BLINK_HALF_PERIOD_MS,
      )
      return () => {
        clearInterval(timer)
        setCursorHidden(false)
      }
    },
  )

  onSettled(() => {
    const controller = new AbortController()
    const { signal } = controller
    const media = window.matchMedia('(prefers-reduced-motion: reduce)')

    setReducedMotion(media.matches)
    setPageHidden(document.hidden)

    document.addEventListener(
      'selectionchange',
      () => {
        if (document.activeElement !== inputEl) return
        notifySelection()
      },
      { signal },
    )
    document.addEventListener('visibilitychange', () => setPageHidden(document.hidden), { signal })
    media.addEventListener('change', () => setReducedMotion(media.matches), { signal })

    props.onReady?.(handle)
    if (document.activeElement === inputEl) {
      const target = getRestoredSelection()
      inputEl.setSelectionRange(target.start, target.end)
      setSelfFocused(true)
      props.onSelectionChange(target)
    }

    return () => {
      props.onReady?.(undefined)
      controller.abort()
    }
  })

  const containerStyle = createMemo(
    () => (props.layout?.cssVars ?? undefined) as JSX.CSSProperties | undefined,
  )
  const preStyle = createMemo<JSX.CSSProperties | undefined>(() => {
    const style: JSX.CSSProperties = {}
    if (props.layout) style['font-feature-settings'] = props.layout.fontFeatureSettings
    if (props.fontVariationSettings) {
      style['font-variation-settings'] = props.fontVariationSettings
    }
    return Object.keys(style).length > 0 ? style : undefined
  })

  const preClass = createMemo(() => {
    const classes = [
      "font-os-color font-features-['ss11'_1,'ss12'_1] leading-none select-none sm:font-features-[normal] lg:font-features-['ss13'_1]",
      props.displayOverride != null ? 'whitespace-pre-wrap' : 'whitespace-pre',
    ]
    if (props.showLoadingOverlay) classes.push('opacity-0')
    return classes.join(' ')
  })

  return (
    <div
      data-focused={hasActiveCaret() ? '' : undefined}
      class="bg-canvas border-edge data-focused:border-fg-muted/60 m-auto cursor-text rounded-lg border p-4 transition-colors duration-150 sm:p-5"
      onMouseDown={handleMouseDown}
    >
      <div
        class="terminal-scale relative min-h-(--screen-h) w-(--screen-w)"
        style={containerStyle()}
      >
        <pre
          id="display"
          data-cursor={cursorHidden() || props.displayOverride != null ? 'off' : undefined}
          class={preClass()}
          style={preStyle()}
          aria-hidden="true"
        >
          {displayText()}
        </pre>
        <Show when={props.showLoadingOverlay}>
          <div class="text-fg-muted pointer-events-none absolute inset-0 flex flex-col items-center justify-center gap-2 px-4 text-center text-xs">
            <Show when={props.fontStatus === 'loading'}>
              <p>Loading OpenType OS font ({OS_FONT_SIZE_LABEL})…</p>
            </Show>
            <Show when={props.fontStatus === 'slow'}>
              <p>Still loading OpenType OS font ({OS_FONT_SIZE_LABEL})…</p>
              <button
                type="button"
                onMouseDown={(event) => event.stopPropagation()}
                onClick={() => props.onRetryFont?.()}
                class="border-edge bg-surface text-fg hover:bg-subtle pointer-events-auto inline-flex h-7 cursor-pointer items-center rounded border px-2.5 transition-colors duration-150"
              >
                Retry
              </button>
            </Show>
            <Show when={props.fontStatus === 'error'}>
              <p class="text-danger">Could not load OpenType OS font.</p>
              <div class="pointer-events-auto flex items-center gap-2">
                <button
                  type="button"
                  onMouseDown={(event) => event.stopPropagation()}
                  onClick={() => props.onRetryFont?.()}
                  class="border-edge bg-surface text-fg hover:bg-subtle inline-flex h-7 cursor-pointer items-center rounded border px-2.5 transition-colors duration-150"
                >
                  Retry
                </button>
                <button
                  type="button"
                  onMouseDown={(event) => event.stopPropagation()}
                  onClick={() => props.onOpenSource?.()}
                  class="border-edge bg-surface text-fg-secondary hover:bg-subtle hover:text-fg inline-flex h-7 cursor-pointer items-center rounded border px-2.5 transition-colors duration-150"
                >
                  Open Source
                </button>
              </div>
            </Show>
          </div>
        </Show>
        <textarea
          ref={(el) => (inputEl = el)}
          id="input"
          class="absolute inset-0 h-full w-full resize-none text-transparent caret-transparent outline-none selection:bg-transparent"
          aria-label="OpenType OS input"
          spellcheck="false"
          autocomplete="off"
          autocorrect="off"
          autocapitalize="off"
          autofocus
          defaultValue={props.text}
          onKeyDown={handleKeyDown}
          onInput={(event) => commitInput(event instanceof InputEvent && event.isComposing)}
          onCompositionStart={props.onCompositionStart}
          onCompositionEnd={() => commitInput()}
          onFocus={handleFocus}
          onBlur={handleBlur}
        />
      </div>
    </div>
  )
}
