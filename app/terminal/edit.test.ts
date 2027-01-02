import { describe, expect, it } from 'vite-plus/test'
import {
  CARET,
  INITIAL_INPUT,
  clampSelection,
  commandSegments,
  ensurePromptValue,
  hasNonAscii,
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

describe('hasNonAscii', () => {
  it('returns false for empty and printable ASCII strings', () => {
    expect(hasNonAscii('')).toBe(false)
    expect(hasNonAscii(' ~')).toBe(false)
    expect(hasNonAscii(INITIAL_INPUT)).toBe(false)
  })

  it('returns true for control characters, accented text, CJK, and emoji', () => {
    expect(hasNonAscii('$echo\thi')).toBe(true)
    expect(hasNonAscii('$echo\n')).toBe(true)
    expect(hasNonAscii('$echo \u007F')).toBe(true)
    expect(hasNonAscii('$echo café')).toBe(true)
    expect(hasNonAscii('$echo 你好')).toBe(true)
    expect(hasNonAscii('$echo 🚀')).toBe(true)
  })
})

describe('clampSelection', () => {
  it('clamps both offsets into [minPos, length] and orders start <= end', () => {
    expect(clampSelection('$abc', 0, 0)).toEqual({ start: 1, end: 1 })
    expect(clampSelection('$abc', 2, 10)).toEqual({ start: 2, end: 4 })
    expect(clampSelection('$abc', 4, 2)).toEqual({ start: 2, end: 4 })
    expect(clampSelection('abc', -2, 1)).toEqual({ start: 0, end: 1 })
    expect(clampSelection('', 5, 9)).toEqual({ start: 0, end: 0 })
  })

  it('handles null and undefined offsets', () => {
    expect(clampSelection('$abc', null, null)).toEqual({ start: 4, end: 4 })
    expect(clampSelection('$abc', 2)).toEqual({ start: 2, end: 2 })
    expect(clampSelection('$abc', 2, null)).toEqual({ start: 2, end: 2 })
    expect(clampSelection('$abc', null, 2)).toEqual({ start: 2, end: 4 })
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

  it('protects HTML entities in chrome inline html: scope', () => {
    const input = '$chrome html:&lt;&amp;&gt;;'
    expect(commandSegments(input)).toEqual([
      { start: 1, end: 26 },
      { start: 27, end: 27 },
    ])
  })

  it('protects HTML entities in chrome <, HTML:, and data:text/html, scopes', () => {
    const tag = '$chrome <b>A&nbsp;B</b>;echo ok;'
    expect(commandSegments(tag)).toEqual([
      { start: 1, end: 23 },
      { start: 24, end: 31 },
      { start: 32, end: 32 },
    ])

    const upper = '$  chrome HTML:A&amp;B;'
    expect(commandSegments(upper)).toEqual([
      { start: 1, end: 22 },
      { start: 23, end: 23 },
    ])

    const dataUri = '$chrome DATA:TEXT/HTML,<h1>X&lt;Y</h1>;help;'
    expect(commandSegments(dataUri)).toEqual([
      { start: 1, end: 38 },
      { start: 39, end: 43 },
      { start: 44, end: 44 },
    ])
  })

  it('protects HTML entities in write <filename> <...> scope', () => {
    const input = '$write p <h1>A&amp;B</h1>;chrome file:///p;'
    expect(commandSegments(input)).toEqual([
      { start: 1, end: 25 },
      { start: 26, end: 42 },
      { start: 43, end: 43 },
    ])
  })

  it('enforces write filename rules (1-8 chars, no space or slash) and case-sensitive entities', () => {
    // 8-char filename opens HTML scope
    expect(commandSegments('$write 12345678 <p>A&amp;B</p>;')).toEqual([
      { start: 1, end: 30 },
      { start: 31, end: 31 },
    ])
    // 9-char filename does NOT open HTML scope
    expect(commandSegments('$write 123456789 <p>A&amp;B</p>;')).toEqual([
      { start: 1, end: 25 },
      { start: 26, end: 31 },
      { start: 32, end: 32 },
    ])
    // Slash in filename does NOT open HTML scope
    expect(commandSegments('$write a/b <p>A&amp;B</p>;')).toEqual([
      { start: 1, end: 19 },
      { start: 20, end: 25 },
      { start: 26, end: 26 },
    ])
    // Unknown or wrong-case entities close HTML scope, so a following &lt; also splits
    expect(commandSegments('$chrome html:&AMP;x&lt;;')).toEqual([
      { start: 1, end: 17 },
      { start: 18, end: 22 },
      { start: 23, end: 23 },
      { start: 24, end: 24 },
    ])
    expect(commandSegments('$chrome html:&quot;x&lt;;')).toEqual([
      { start: 1, end: 18 },
      { start: 19, end: 23 },
      { start: 24, end: 24 },
      { start: 25, end: 25 },
    ])
  })

  it('does not enter HTML scope for echoed chrome or non-HTML chrome URLs', () => {
    expect(commandSegments('$echo chrome html:&lt;;')).toEqual([
      { start: 1, end: 21 },
      { start: 22, end: 22 },
      { start: 23, end: 23 },
    ])
    expect(commandSegments('$CHROME html:&lt;;')).toEqual([
      { start: 1, end: 16 },
      { start: 17, end: 17 },
      { start: 18, end: 18 },
    ])
    expect(commandSegments('$chrome about:help&lt;;')).toEqual([
      { start: 1, end: 21 },
      { start: 22, end: 22 },
      { start: 23, end: 23 },
    ])
  })

  it('closes HTML scope on the first unprotected semicolon', () => {
    const input = '$chrome <b>&amp;</b>;echo &lt;;'
    expect(commandSegments(input)).toEqual([
      { start: 1, end: 20 },
      { start: 21, end: 29 },
      { start: 30, end: 30 },
      { start: 31, end: 31 },
    ])
  })

  it('matches markup.py when a preceding candidate semicolon creates a new command boundary', () => {
    const input = '$echo &lt;chrome <p>A&amp;B</p>;'
    expect(commandSegments(input)).toEqual([
      { start: 1, end: 9 },
      { start: 10, end: 31 },
      { start: 32, end: 32 },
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

  it('moves across commands containing protected HTML entities', () => {
    const input = '$write p <h1>A&amp;B</h1>;chrome file:///p;'
    expect(moveCommandPosition(input, 28, -1, null)).toEqual({
      position: 3,
      preferredCol: 2,
    })
    expect(moveCommandPosition(input, 20, 1, null)).toEqual({
      position: 42,
      preferredCol: 19,
    })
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

  it('clamps caret insertion position to prompt and end bounds', () => {
    expect(renderCaretText('$echo hi', 0, true)).toBe(`$${CARET}echo hi`)
    expect(renderCaretText('$echo hi', 99, true)).toBe(`$echo hi${CARET}`)
  })

  it('defaults null selectionStart to value length', () => {
    expect(renderCaretText('$echo hi', null, true)).toBe(`$echo hi${CARET}`)
  })
})
