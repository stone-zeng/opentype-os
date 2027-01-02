export const CARET = '\u034F'
export const INITIAL_INPUT = '$help;llm what is opentype os;chrome about:help;'

const HTML_ENTITIES = ['&lt;', '&gt;', '&amp;', '&nbsp;'] as const
const HTML_ENTITY_PREFIXES = HTML_ENTITIES.map((entity) => entity.slice(0, -1))
const INLINE_HTML_PREFIXES = ['<', 'html:', 'data:text/html,'] as const
const MAX_WRITE_FILENAME_LEN = 8

export interface PromptValueResult {
  value: string
  selectionStart: number | null
  selectionEnd: number | null
  changed: boolean
}

export interface SelectionRange {
  start: number
  end: number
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

export function hasNonAscii(value: string): boolean {
  for (let i = 0; i < value.length; i += 1) {
    const code = value.charCodeAt(i)
    if (code < 0x20 || code > 0x7e) {
      return true
    }
  }
  return false
}

export function clampSelection(
  value: string,
  start: number | null,
  end?: number | null,
): SelectionRange {
  const minPos = value.startsWith('$') ? 1 : 0
  const maxPos = value.length
  const clamp = (pos: number | null | undefined) =>
    Math.min(maxPos, Math.max(minPos, pos ?? maxPos))
  const nextStart = clamp(start)
  const nextEnd = clamp(end ?? start)
  return nextStart <= nextEnd
    ? { start: nextStart, end: nextEnd }
    : { start: nextEnd, end: nextStart }
}

type TokenKind = 'gap' | 'html' | 'end' | 'candidate'

function startsWithIgnoreCase(value: string, index: number, prefix: string): boolean {
  if (index + prefix.length > value.length) return false
  return value.slice(index, index + prefix.length).toLowerCase() === prefix
}

function isFilenameChar(ch: string): boolean {
  return ch !== ' ' && ch !== '/' && ch !== ';'
}

function isWriteHtmlBefore(
  value: string,
  start: number,
  spaceIndex: number,
  isBoundary: (idx: number) => boolean,
): boolean {
  if (value[spaceIndex + 1] !== '<') return false
  const cmd = 'write '
  for (let len = 1; len <= MAX_WRITE_FILENAME_LEN; len += 1) {
    const fileStart = spaceIndex - len
    const cmdStart = fileStart - cmd.length
    if (cmdStart < start) break
    if (!isFilenameChar(value[fileStart])) break
    if (isBoundary(cmdStart) && value.slice(cmdStart, fileStart) === cmd) {
      return true
    }
  }
  return false
}

export function commandSegments(value: string): CommandSegment[] {
  const start = value.startsWith('$') ? 1 : 0
  const kinds = Array.from<TokenKind | undefined>({ length: value.length })
  const isBoundary = (idx: number): boolean => {
    if (idx === start) return true
    const prev = kinds[idx - 1]
    return prev === 'gap' || prev === 'end' || prev === 'candidate'
  }

  // Pass 1: mirror protect_entities in src/display/browser/markup.py.
  for (let i = start; i < value.length; i += 1) {
    const ch = value[i]
    if (ch === ' ') {
      if (isBoundary(i)) {
        kinds[i] = 'gap'
      } else if (
        i - 6 >= start &&
        isBoundary(i - 6) &&
        value.slice(i - 6, i) === 'chrome' &&
        INLINE_HTML_PREFIXES.some((prefix) => startsWithIgnoreCase(value, i + 1, prefix))
      ) {
        kinds[i] = 'html'
      } else if (isWriteHtmlBefore(value, start, i, isBoundary)) {
        kinds[i] = 'html'
      }
    } else if (ch === ';') {
      const isEntity = HTML_ENTITY_PREFIXES.some(
        (prefix) => i - prefix.length >= start && value.slice(i - prefix.length, i) === prefix,
      )
      kinds[i] = isEntity ? 'candidate' : 'end'
    }
  }

  // Pass 2: protect entity semicolons only while an HTML scope is open.
  const segments: CommandSegment[] = []
  let segStart = start
  let inHtml = false
  for (let i = start; i < value.length; i += 1) {
    const kind = kinds[i]
    if (kind === 'html') {
      inHtml = true
    } else if (kind === 'end' || (kind === 'candidate' && !inHtml)) {
      segments.push({ start: segStart, end: i })
      segStart = i + 1
      inHtml = false
    }
  }
  segments.push({ start: segStart, end: value.length })
  return segments
}

export function moveCommandPosition(
  value: string,
  selectionStart: number | null,
  direction: -1 | 1,
  preferredCol: number | null,
): MoveCommandResult {
  const segments = commandSegments(value)
  const { start: pos } = clampSelection(value, selectionStart)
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
  const { start: pos } = clampSelection(value, selectionStart)
  return value.slice(0, pos) + CARET + value.slice(pos)
}
