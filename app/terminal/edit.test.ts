import { describe, expect, it } from 'vite-plus/test'
import {
  CARET,
  INITIAL_INPUT,
  commandSegments,
  ensurePromptValue,
  moveCommandPosition,
  renderCaretText,
} from './edit'

describe('constants', () => {
  it('uses combining grapheme joiner as the caret marker', () => {
    expect(CARET).toBe('\u034F')
  })

  it('starts the initial input with a prompt and no newlines', () => {
    expect(INITIAL_INPUT.startsWith('$')).toBe(true)
    expect(INITIAL_INPUT).not.toMatch(/[\r\n]/)
  })
})

describe('ensurePromptValue', () => {
  it('leaves a valid single-line prompt unchanged', () => {
    expect(ensurePromptValue('$echo hi;', 5, 8)).toEqual({
      value: '$echo hi;',
      selectionStart: 5,
      selectionEnd: 8,
      changed: false,
    })
  })

  it('prepends $ when missing and shifts selection offsets by 1', () => {
    expect(ensurePromptValue('echo hi', 2, 5)).toEqual({
      value: '$echo hi',
      selectionStart: 3,
      selectionEnd: 6,
      changed: true,
    })
  })

  it('handles an empty string', () => {
    expect(ensurePromptValue('', 0, 0)).toEqual({
      value: '$',
      selectionStart: 1,
      selectionEnd: 1,
      changed: true,
    })
  })

  it('strips line breaks and adjusts selection offsets', () => {
    expect(ensurePromptValue('$a\nb\r\nc', 1, 7)).toEqual({
      value: '$abc',
      selectionStart: 1,
      selectionEnd: 4,
      changed: true,
    })
    expect(ensurePromptValue('$a\nb\nc', 4, 5)).toEqual({
      value: '$abc',
      selectionStart: 3,
      selectionEnd: 3,
      changed: true,
    })
  })

  it('strips line breaks and prepends $ together', () => {
    expect(ensurePromptValue('a\r\nb', 3, 4)).toEqual({
      value: '$ab',
      selectionStart: 2,
      selectionEnd: 3,
      changed: true,
    })
  })

  it('preserves null selection offsets', () => {
    expect(ensurePromptValue('a\nb', null, null)).toEqual({
      value: '$ab',
      selectionStart: null,
      selectionEnd: null,
      changed: true,
    })
  })
})

describe('commandSegments', () => {
  it('splits commands after the leading $', () => {
    expect(commandSegments('$echo a;cat b;')).toEqual([
      { start: 1, end: 7 },
      { start: 8, end: 13 },
      { start: 14, end: 14 },
    ])
  })

  it('handles a bare prompt', () => {
    expect(commandSegments('$')).toEqual([{ start: 1, end: 1 }])
  })

  it('handles input without a leading $', () => {
    expect(commandSegments('a;bb')).toEqual([
      { start: 0, end: 1 },
      { start: 2, end: 4 },
    ])
  })
})

describe('moveCommandPosition', () => {
  const sample = '$abcdef;hi;123456'

  it('moves up and down preserving preferredCol across shorter segments', () => {
    const up1 = moveCommandPosition(sample, 16, -1, null)
    expect(up1).toEqual({ position: 10, preferredCol: 5 })

    const up2 = moveCommandPosition(sample, up1.position, -1, up1.preferredCol)
    expect(up2).toEqual({ position: 6, preferredCol: 5 })

    const down1 = moveCommandPosition(sample, up2.position, 1, up2.preferredCol)
    expect(down1).toEqual({ position: 10, preferredCol: 5 })

    const down2 = moveCommandPosition(sample, down1.position, 1, down1.preferredCol)
    expect(down2).toEqual({ position: 16, preferredCol: 5 })
  })

  it('clamps to start of first segment when moving up from first command', () => {
    expect(moveCommandPosition(sample, 4, -1, null)).toEqual({
      position: 1,
      preferredCol: 3,
    })
  })

  it('clamps to end of last segment when moving down from last command', () => {
    expect(moveCommandPosition(sample, 12, 1, null)).toEqual({
      position: 17,
      preferredCol: 1,
    })
  })

  it('clamps selectionStart below the prompt and handles null', () => {
    expect(moveCommandPosition('$abc;def', 0, 1, null)).toEqual({
      position: 5,
      preferredCol: 0,
    })
    expect(moveCommandPosition('$abc;def', null, -1, null)).toEqual({
      position: 4,
      preferredCol: 3,
    })
  })
})

describe('renderCaretText', () => {
  it('returns raw text when unfocused', () => {
    expect(renderCaretText('$echo hi', 3, false)).toBe('$echo hi')
  })

  it('inserts CARET at selectionStart when focused', () => {
    expect(renderCaretText('$echo hi', 5, true)).toBe(`$echo${CARET} hi`)
  })

  it('clamps caret insertion position to at least 1', () => {
    expect(renderCaretText('$echo hi', 0, true)).toBe(`$${CARET}echo hi`)
  })

  it('defaults null selectionStart to value length', () => {
    expect(renderCaretText('$echo hi', null, true)).toBe(`$echo hi${CARET}`)
  })
})
