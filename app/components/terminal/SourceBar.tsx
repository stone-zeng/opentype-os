import { createEffect, createSignal, onSettled, Show, untrack } from 'solid-js'
import { clampSelection, type SelectionRange } from '../../terminal/edit'
import { CheckIcon, CopyIcon, CornerDownLeftIcon } from '../icons'
import {
  ensurePromptOnElement,
  handlePromptKeyDown,
  insertSemicolonOnElement,
  readSelection,
} from './promptInput'

const COPIED_RESET_MS = 1500

export interface SourceBarHandle {
  syncFromExternal: (value: string, start: number, end: number) => void
}

interface SourceBarProps {
  open: boolean
  text: string
  selection: SelectionRange
  onClose: () => void
  onCompositionStart: () => void
  onChange: (value: string, selection: SelectionRange) => void
  onSelectionChange: (selection: SelectionRange) => void
  onFocusChange: (focused: boolean) => void
  onReady?: (handle: SourceBarHandle | undefined) => void
}

export function SourceBar(props: SourceBarProps) {
  const [copyStatus, setCopyStatus] = createSignal<'idle' | 'copied' | 'error'>('idle')

  let inputEl!: HTMLInputElement
  let preferredCol: number | null = null
  let copyTimer: number | undefined

  const notifySelection = () => {
    props.onSelectionChange(readSelection(inputEl))
  }

  const commitInput = (isComposing = false) => {
    preferredCol = null
    if (!isComposing) ensurePromptOnElement(inputEl)
    props.onChange(inputEl.value, readSelection(inputEl))
  }

  const submitSemicolon = () => {
    if (document.activeElement !== inputEl) {
      inputEl.focus({ preventScroll: true })
    }
    insertSemicolonOnElement(inputEl)
    commitInput()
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

  const handleCopy = async () => {
    inputEl.focus({ preventScroll: true })
    clearTimeout(copyTimer)
    try {
      await navigator.clipboard.writeText(inputEl.value)
      setCopyStatus('copied')
    } catch {
      setCopyStatus('error')
    }
    copyTimer = window.setTimeout(() => setCopyStatus('idle'), COPIED_RESET_MS)
  }

  const handle: SourceBarHandle = {
    syncFromExternal: (value, start, end) => {
      if (inputEl.value !== value) inputEl.value = value
      const range = clampSelection(value, start, end)
      if (document.activeElement === inputEl) {
        inputEl.setSelectionRange(range.start, range.end)
      }
    },
  }

  createEffect(
    () => props.open,
    (open) => {
      if (!open) return
      const range = untrack(() => props.selection)
      inputEl.focus({ preventScroll: true })
      inputEl.setSelectionRange(range.start, range.end)
    },
  )

  onSettled(() => {
    const controller = new AbortController()
    const { signal } = controller

    props.onReady?.(handle)
    document.addEventListener(
      'selectionchange',
      () => {
        if (document.activeElement !== inputEl) return
        notifySelection()
      },
      { signal },
    )

    return () => {
      clearTimeout(copyTimer)
      props.onReady?.(undefined)
      props.onFocusChange(false)
      controller.abort()
    }
  })

  return (
    <div class="flex w-full items-center gap-2 text-xs">
      <input
        ref={(el) => (inputEl = el)}
        id="source-input"
        type="text"
        defaultValue={props.text}
        spellcheck="false"
        autocomplete="off"
        autocorrect="off"
        autocapitalize="off"
        aria-label="Single-line command source"
        class="text-fg font-ui focus:bg-canvas h-7 min-w-0 flex-1 rounded-sm bg-transparent px-2 text-xs focus-visible:outline-1 focus-visible:-outline-offset-1"
        onKeyDown={handleKeyDown}
        onMouseDown={() => (preferredCol = null)}
        onInput={(event) => commitInput(event instanceof InputEvent && event.isComposing)}
        onCompositionStart={() => props.onCompositionStart()}
        onCompositionEnd={() => commitInput()}
        onFocus={() => props.onFocusChange(true)}
        onBlur={() => props.onFocusChange(false)}
      />
      <Show when={copyStatus() === 'error'}>
        <span role="alert" class="text-warn">
          Copy manually
        </span>
      </Show>
      <button
        type="button"
        onPointerDown={(event) => event.preventDefault()}
        onClick={submitSemicolon}
        aria-label="Submit command"
        title="Submit command (;)"
        class="bar-button sm:hidden"
      >
        <CornerDownLeftIcon class="size-3.5" />
      </button>
      <button
        type="button"
        onPointerDown={(event) => event.preventDefault()}
        onClick={handleCopy}
        aria-label={copyStatus() === 'copied' ? 'Copied' : 'Copy source'}
        title={copyStatus() === 'copied' ? 'Copied' : 'Copy source'}
        class="bar-button"
      >
        <Show when={copyStatus() === 'copied'} fallback={<CopyIcon class="size-3.5" />}>
          <CheckIcon class="text-success size-3.5" />
        </Show>
      </button>
      <button type="button" onClick={props.onClose} class="bar-button hidden sm:inline-flex">
        Esc
      </button>
    </div>
  )
}
