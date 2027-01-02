import type { JSX } from '@solidjs/web'
import { createEffect, createMemo, createSignal, onSettled } from 'solid-js'
import { clampSelection, renderCaretText, type SelectionRange } from '../../terminal/edit'
import type { ResolvedLayout } from '../../terminal/layout'
import {
  ensurePromptOnElement,
  handlePromptKeyDown,
  insertSemicolonOnElement,
  readSelection,
} from './promptInput'

const BLINK_HALF_PERIOD_MS = 530

export interface TerminalSurfaceHandle {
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
  let composing = false
  let lastSelection: SelectionRange | null = null

  const hasActiveCaret = createMemo(() => selfFocused() || Boolean(props.externalFocused))
  const shouldBlink = createMemo(() => !reducedMotion() && !pageHidden())

  const displayText = createMemo(() => renderCaretText(props.text, props.selection.start, true))

  const resetBlink = () => setBlinkTick((n) => n + 1)

  const syncFromPropsIfNeeded = () => {
    if (composing || inputEl.value === props.text) return
    inputEl.value = props.text
    lastSelection = clampSelection(props.text, props.selection.start, props.selection.end)
  }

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
    composing = isComposing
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
    syncFromPropsIfNeeded()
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
    syncFromPropsIfNeeded()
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
      syncFromPropsIfNeeded()
      const target = getRestoredSelection()
      inputEl.focus({ preventScroll: true })
      inputEl.setSelectionRange(target.start, target.end)
      setSelfFocused(true)
      props.onSelectionChange(target)
      resetBlink()
    },
    submitSemicolon: () => {
      syncFromPropsIfNeeded()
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
  const preStyle = createMemo<JSX.CSSProperties | undefined>(() =>
    props.layout ? { 'font-feature-settings': props.layout.fontFeatureSettings } : undefined,
  )

  return (
    <div
      data-focused={hasActiveCaret() ? '' : undefined}
      class="bg-canvas border-edge data-focused:border-fg-muted/60 m-auto cursor-text rounded-lg border p-4 transition-colors duration-150 sm:p-5"
      onMouseDown={handleMouseDown}
    >
      <div
        class="relative min-h-(--screen-h) min-w-(--screen-w) text-base md:text-lg lg:text-xl xl:text-2xl"
        style={containerStyle()}
      >
        <pre
          id="display"
          data-cursor={cursorHidden() ? 'off' : undefined}
          class="font-os-color font-features-['ss11'_1,'ss12'_1] leading-none whitespace-pre select-none sm:font-features-[normal] lg:font-features-['ss13'_1]"
          style={preStyle()}
          aria-hidden="true"
        >
          {displayText()}
        </pre>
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
          onCompositionStart={() => (composing = true)}
          onCompositionEnd={() => commitInput()}
          onFocus={handleFocus}
          onBlur={handleBlur}
        />
      </div>
    </div>
  )
}
