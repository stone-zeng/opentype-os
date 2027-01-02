import { createEffect, createSignal, onSettled, Show } from 'solid-js'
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
  hasNonAscii: boolean
  onChange: (value: string, selection: SelectionRange) => void
  onSelectionChange: (selection: SelectionRange) => void
  onFocusChange: (focused: boolean) => void
  onReady?: (handle: SourceBarHandle | undefined) => void
}

async function copyToClipboard(value: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(value)
      return true
    }
  } catch {
    // Fall back to legacy execCommand below.
  }
  try {
    const temp = document.createElement('textarea')
    temp.value = value
    temp.setAttribute('readonly', '')
    temp.style.position = 'fixed'
    temp.style.opacity = '0'
    document.body.append(temp)
    temp.select()
    const ok = document.execCommand('copy')
    temp.remove()
    return ok
  } catch {
    return false
  }
}

export function SourceBar(props: SourceBarProps) {
  const [copied, setCopied] = createSignal(false)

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

  const handleCopy = () => {
    void copyToClipboard(props.text).then((ok) => {
      if (!ok) return
      clearTimeout(copyTimer)
      setCopied(true)
      copyTimer = window.setTimeout(() => setCopied(false), COPIED_RESET_MS)
    })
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
    () => ({ open: props.open, text: props.text, selection: props.selection }),
    ({ open, text, selection }, prev) => {
      if (!open || prev?.open) return
      if (inputEl.value !== text) inputEl.value = text
      const range = clampSelection(inputEl.value, selection.start, selection.end)
      inputEl.focus({ preventScroll: true })
      inputEl.setSelectionRange(range.start, range.end)
      props.onFocusChange(true)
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
    <div class="pointer-events-none absolute inset-x-0 bottom-0 z-10 overflow-hidden">
      <section
        aria-label="Source editor"
        aria-hidden={props.open ? undefined : 'true'}
        inert={!props.open}
        data-open={props.open ? '' : undefined}
        class="border-edge bg-surface pointer-events-auto flex h-9 translate-y-full items-center gap-2 border-t px-3 text-xs transition-transform duration-150 ease-out data-open:translate-y-0 motion-reduce:transition-none sm:px-4"
      >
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
          class="bg-canvas border-edge text-fg font-ui h-7 min-w-0 flex-1 rounded border px-2 text-xs outline-none"
          onKeyDown={handleKeyDown}
          onMouseDown={() => (preferredCol = null)}
          onInput={(event) => commitInput(event instanceof InputEvent && event.isComposing)}
          onCompositionEnd={() => commitInput()}
          onFocus={() => props.onFocusChange(true)}
          onBlur={() => props.onFocusChange(false)}
        />
        <Show when={props.hasNonAscii}>
          <span
            class="text-warn shrink-0"
            title="OpenType OS commands support printable ASCII (0x20–0x7E)"
          >
            ASCII only
          </span>
        </Show>
        <div class="flex shrink-0 items-center gap-1">
          <button
            type="button"
            onMouseDown={(event) => event.preventDefault()}
            onClick={submitSemicolon}
            aria-label="Submit command"
            title="Submit command (;)"
            class="text-fg-muted hover:bg-subtle hover:text-fg inline-flex size-7 cursor-pointer items-center justify-center rounded transition-colors duration-150"
          >
            <CornerDownLeftIcon class="size-3.5" />
          </button>
          <button
            type="button"
            onClick={handleCopy}
            aria-label={copied() ? 'Copied' : 'Copy source'}
            title={copied() ? 'Copied' : 'Copy source'}
            class="text-fg-muted hover:bg-subtle hover:text-fg inline-flex size-7 cursor-pointer items-center justify-center rounded transition-colors duration-150"
          >
            <Show when={copied()} fallback={<CopyIcon class="size-3.5" />}>
              <CheckIcon class="text-success size-3.5" />
            </Show>
          </button>
        </div>
      </section>
    </div>
  )
}
