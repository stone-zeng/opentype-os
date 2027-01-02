import { describe, expect, it } from 'vite-plus/test'
import { AXIS_META } from './controls'
import { QUICK_EXAMPLES } from './examples'

describe('QUICK_EXAMPLES', () => {
  it('defines unique ASCII commands with valid axis bounds', () => {
    const ids = new Set<string>()
    for (const example of QUICK_EXAMPLES) {
      expect(example.id.length).toBeGreaterThan(0)
      expect(ids.has(example.id)).toBe(false)
      ids.add(example.id)

      expect(example.label.trim().length).toBeGreaterThan(0)
      expect(example.description.trim().length).toBeGreaterThan(0)
      expect(example.command.startsWith('$')).toBe(true)
      expect(example.command.endsWith(';')).toBe(true)

      for (const ch of example.command) {
        const code = ch.charCodeAt(0)
        expect(code).toBeGreaterThanOrEqual(0x20)
        expect(code).toBeLessThanOrEqual(0x7e)
      }

      if (example.axes) {
        for (const [axis, value] of Object.entries(example.axes)) {
          const meta = AXIS_META[axis as keyof typeof AXIS_META]
          expect(meta).toBeDefined()
          expect(value).toBeGreaterThanOrEqual(meta.min)
          expect(value).toBeLessThanOrEqual(meta.max)
        }
      }
    }
  })
})
