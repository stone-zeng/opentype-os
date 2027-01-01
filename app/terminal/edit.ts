export const CARET = '\u034F'
export const INITIAL_INPUT = '$help;llm what is opentype os;chrome about:help;'

export interface PromptValueResult {
  value: string
  selectionStart: number | null
  selectionEnd: number | null
  changed: boolean
}

export interface CommandSegment {
  start: number
  end: number
}

export interface MoveCommandResult {
  position: number
  preferredCol: number
}

export function ensurePromptValue(
  value: string,
  selectionStart: number | null,
  selectionEnd: number | null,
): PromptValueResult {
  let nextValue = value
  let start = selectionStart
  let end = selectionEnd
  let changed = false

  if (/[\r\n]/.test(nextValue)) {
    if (start !== null) {
      start -= (nextValue.slice(0, start).match(/[\r\n]/g) ?? []).length
    }
    if (end !== null) {
      end -= (nextValue.slice(0, end).match(/[\r\n]/g) ?? []).length
    }
    nextValue = nextValue.replace(/[\r\n]+/g, '')
    changed = true
  }

  if (!nextValue.startsWith('$')) {
    nextValue = '$' + nextValue
    if (start !== null) start += 1
    if (end !== null) end += 1
    changed = true
  }

  return {
    value: nextValue,
    selectionStart: start,
    selectionEnd: end,
    changed,
  }
}

export function commandSegments(value: string): CommandSegment[] {
  const segments: CommandSegment[] = []
  let start = value.startsWith('$') ? 1 : 0
  for (let i = start; i < value.length; i += 1) {
    if (value[i] === ';') {
      segments.push({ start, end: i })
      start = i + 1
    }
  }
  segments.push({ start, end: value.length })
  return segments
}

export function moveCommandPosition(
  value: string,
  selectionStart: number | null,
  direction: -1 | 1,
  preferredCol: number | null,
): MoveCommandResult {
  const segments = commandSegments(value)
  const minPos = value.startsWith('$') ? 1 : 0
  const pos = Math.max(minPos, selectionStart ?? value.length)
  const found = segments.findIndex((seg) => pos >= seg.start && pos <= seg.end)
  const index = found === -1 ? segments.length - 1 : found
  const nextPreferredCol = preferredCol === null ? pos - segments[index].start : preferredCol
  const nextIndex = index + direction
  const position =
    nextIndex < 0
      ? segments[0].start
      : nextIndex >= segments.length
        ? segments[segments.length - 1].end
        : Math.min(segments[nextIndex].start + nextPreferredCol, segments[nextIndex].end)
  return { position, preferredCol: nextPreferredCol }
}

export function renderCaretText(
  value: string,
  selectionStart: number | null,
  isFocused: boolean,
): string {
  if (!isFocused) {
    return value
  }
  const pos = Math.max(1, selectionStart ?? value.length)
  return value.slice(0, pos) + CARET + value.slice(pos)
}
