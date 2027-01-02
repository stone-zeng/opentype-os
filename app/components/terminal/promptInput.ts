import {
  clampSelection,
  ensurePromptValue,
  moveCommandPosition,
  type SelectionRange,
} from '../../terminal/edit'

export type PromptInputElement = HTMLInputElement | HTMLTextAreaElement

export interface PromptKeyDownOptions {
  event: KeyboardEvent
  el: PromptInputElement
  preferredCol: number | null
  setPreferredCol: (col: number | null) => void
  onCommit: () => void
  onSelectionMove: () => void
}

export function ensurePromptOnElement(el: PromptInputElement): void {
  const next = ensurePromptValue(el.value, el.selectionStart, el.selectionEnd)
  if (!next.changed) return
  el.value = next.value
  if (next.selectionStart !== null && next.selectionEnd !== null) {
    el.setSelectionRange(next.selectionStart, next.selectionEnd)
  }
}

export function readSelection(el: PromptInputElement): SelectionRange {
  return clampSelection(el.value, el.selectionStart, el.selectionEnd)
}

export function insertSemicolonOnElement(el: PromptInputElement): void {
  const range = readSelection(el)
  el.setRangeText(';', range.start, range.end, 'end')
}

export function handlePromptKeyDown(options: PromptKeyDownOptions): void {
  const { event, el, preferredCol, setPreferredCol, onCommit, onSelectionMove } = options
  const plain = !event.shiftKey && !event.metaKey && !event.ctrlKey && !event.altKey

  if (plain && !event.isComposing && (event.key === 'ArrowUp' || event.key === 'ArrowDown')) {
    event.preventDefault()
    const { position, preferredCol: col } = moveCommandPosition(
      el.value,
      el.selectionStart,
      event.key === 'ArrowUp' ? -1 : 1,
      preferredCol,
    )
    setPreferredCol(col)
    el.setSelectionRange(position, position)
    onSelectionMove()
    return
  }

  setPreferredCol(null)
  const { selectionStart: start, selectionEnd: end } = el
  const atPrompt = start === 1 && end === 1

  if (event.key === 'Enter' && !event.isComposing) {
    event.preventDefault()
    insertSemicolonOnElement(el)
    onCommit()
  } else if (
    (event.key === 'Backspace' && atPrompt) ||
    (plain && event.key === 'ArrowLeft' && atPrompt)
  ) {
    event.preventDefault()
  } else if (event.key === 'Delete' && start === 0 && end === 0) {
    event.preventDefault()
    el.setSelectionRange(1, 1)
    onSelectionMove()
  } else if (plain && event.key === 'Home') {
    event.preventDefault()
    el.setSelectionRange(1, 1)
    onSelectionMove()
  }
}
