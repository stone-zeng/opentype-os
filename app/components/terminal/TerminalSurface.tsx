import { createSignal, onSettled } from 'solid-js'
import {
  INITIAL_INPUT,
  ensurePromptValue,
  moveCommandPosition,
  renderCaretText,
} from '../../terminal/edit'

const BLINK_HALF_PERIOD_MS = 530

export function TerminalSurface() {
  const [displayText, setDisplayText] = createSignal(INITIAL_INPUT)
  const [cursorHidden, setCursorHidden] = createSignal(false)

  let inputEl!: HTMLTextAreaElement
  let reducedMotion: MediaQueryList | undefined
  let blinkTimer: number | undefined
  let preferredCol: number | null = null

  const stopBlink = () => {
    clearInterval(blinkTimer)
    blinkTimer = undefined
    setCursorHidden(false)
  }

  const startBlink = () => {
    stopBlink()
    if (reducedMotion?.matches || document.hidden) return
    blinkTimer = window.setInterval(
      () => setCursorHidden((hidden) => !hidden),
      BLINK_HALF_PERIOD_MS,
    )
  }

  const syncDisplay = () =>
    setDisplayText(
      renderCaretText(inputEl.value, inputEl.selectionStart, document.activeElement === inputEl),
    )

  const handleActivity = () => {
    syncDisplay()
    startBlink()
  }

  const ensurePrompt = () => {
    const next = ensurePromptValue(inputEl.value, inputEl.selectionStart, inputEl.selectionEnd)
    if (!next.changed) return
    inputEl.value = next.value
    if (next.selectionStart !== null && next.selectionEnd !== null) {
      inputEl.setSelectionRange(next.selectionStart, next.selectionEnd)
    }
  }

  const commitInput = (isComposing = false) => {
    preferredCol = null
    if (!isComposing) ensurePrompt()
    handleActivity()
  }

  const handleKeyDown = (event: KeyboardEvent) => {
    const plain = !event.shiftKey && !event.metaKey && !event.ctrlKey && !event.altKey
    if (plain && !event.isComposing && (event.key === 'ArrowUp' || event.key === 'ArrowDown')) {
      event.preventDefault()
      const { position, preferredCol: col } = moveCommandPosition(
        inputEl.value,
        inputEl.selectionStart,
        event.key === 'ArrowUp' ? -1 : 1,
        preferredCol,
      )
      preferredCol = col
      inputEl.setSelectionRange(position, position)
      handleActivity()
      return
    }

    preferredCol = null
    const { selectionStart: start, selectionEnd: end } = inputEl
    const atPrompt = start === 1 && end === 1

    if (event.key === 'Enter' && !event.isComposing) {
      event.preventDefault()
      const pos = start ?? inputEl.value.length
      inputEl.setRangeText(';', pos, end ?? pos, 'end')
      commitInput()
    } else if (
      (event.key === 'Backspace' && atPrompt) ||
      (plain && event.key === 'ArrowLeft' && atPrompt)
    ) {
      event.preventDefault()
    } else if (event.key === 'Delete' && start === 0 && end === 0) {
      event.preventDefault()
      inputEl.setSelectionRange(1, 1)
    } else if (plain && event.key === 'Home') {
      event.preventDefault()
      inputEl.setSelectionRange(1, 1)
      handleActivity()
    }
  }

  onSettled(() => {
    const controller = new AbortController()
    const { signal } = controller
    reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)')

    document.addEventListener(
      'selectionchange',
      () => document.activeElement === inputEl && handleActivity(),
      { signal },
    )
    document.addEventListener('visibilitychange', startBlink, { signal })
    reducedMotion.addEventListener('change', startBlink, { signal })

    handleActivity()
    return () => {
      stopBlink()
      controller.abort()
    }
  })

  return (
    <div class="relative m-auto min-h-(--screen-h) min-w-(--screen-w) text-base md:text-lg lg:text-xl xl:text-2xl">
      <pre
        id="display"
        data-cursor={cursorHidden() ? 'off' : undefined}
        class="font-os-color font-features-['ss11'_1,'ss12'_1] leading-none whitespace-pre select-none sm:font-features-[normal] lg:font-features-['ss13'_1]"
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
        defaultValue={INITIAL_INPUT}
        onKeyDown={handleKeyDown}
        onMouseDown={() => (preferredCol = null)}
        onInput={(event) => commitInput(event instanceof InputEvent && event.isComposing)}
        onCompositionEnd={() => commitInput()}
        onFocus={handleActivity}
        onBlur={syncDisplay}
      />
    </div>
  )
}
