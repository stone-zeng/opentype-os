import { describe, expect, it } from 'vite-plus/test'
import { DEFAULT_AXES, DEFAULT_FEATURES, cloneAxes, cloneFeatures } from '../data/controls'
import { getNextUncompletedChapter } from './chapters'
import {
  COMPLETED_CHAPTERS_STORAGE_KEY,
  INTRO_SEEN_STORAGE_KEY,
  createDefaultSnapshot,
  createSessionManager,
  readCompletedChapters,
  readIntroSeen,
  writeCompletedChapters,
  writeIntroSeen,
} from './sessions'

function createMemoryStorage(): Pick<Storage, 'getItem' | 'setItem' | 'removeItem'> {
  const data = new Map<string, string>()
  return {
    getItem: (key) => data.get(key) ?? null,
    setItem: (key, value) => {
      data.set(key, value)
    },
    removeItem: (key) => {
      data.delete(key)
    },
  }
}

describe('guide persistence helpers', () => {
  it('reads and writes introSeen safely', () => {
    const storage = createMemoryStorage()
    expect(readIntroSeen(storage)).toBe(false)
    writeIntroSeen(true, storage)
    expect(storage.getItem(INTRO_SEEN_STORAGE_KEY)).toBe('1')
    expect(readIntroSeen(storage)).toBe(true)
    writeIntroSeen(false, storage)
    expect(readIntroSeen(storage)).toBe(false)
  })

  it('reads and deduplicates completed chapters', () => {
    const storage = createMemoryStorage()
    expect(readCompletedChapters(storage)).toEqual([])
    writeCompletedChapters(['ch01', 'ch02', 'ch01'], storage)
    expect(readCompletedChapters(storage)).toEqual(['ch01', 'ch02'])
    storage.setItem(COMPLETED_CHAPTERS_STORAGE_KEY, 'not-json')
    expect(readCompletedChapters(storage)).toEqual([])
  })

  it('swallows storage exceptions', () => {
    const throwing: Pick<Storage, 'getItem' | 'setItem' | 'removeItem'> = {
      getItem: () => {
        throw new Error('blocked')
      },
      setItem: () => {
        throw new Error('blocked')
      },
      removeItem: () => {
        throw new Error('blocked')
      },
    }
    expect(readIntroSeen(throwing)).toBe(false)
    expect(readCompletedChapters(throwing)).toEqual([])
    expect(() => writeIntroSeen(true, throwing)).not.toThrow()
    expect(() => writeCompletedChapters(['ch01'], throwing)).not.toThrow()
  })
})

describe('createSessionManager', () => {
  it('isolates personal and chapter sessions across switches', () => {
    const manager = createSessionManager('$help;')
    const personal = {
      ...createDefaultSnapshot('$echo mine;'),
      axes: { ...cloneAxes(DEFAULT_AXES), HIST: 2 },
    }

    const enter1 = manager.enterChapter('ch01', personal)
    expect(enter1.isFresh).toBe(true)
    expect(enter1.snapshot.text).toBe('$')
    expect(enter1.snapshot.axes.HIST).toBe(33)
    expect(manager.getActiveId()).toBe('ch01')

    const ch1Edited = {
      ...createDefaultSnapshot('$echo world;'),
      features: { ...cloneFeatures(DEFAULT_FEATURES), cv01: true },
    }
    manager.setChapterProgress('ch01', { stepIndex: 3, waitSatisfied: false })

    const backPersonal = manager.enterPersonal(ch1Edited)
    expect(backPersonal.text).toBe('$echo mine;')
    expect(backPersonal.axes.HIST).toBe(2)
    expect(backPersonal.features.cv01).toBe(false)

    const reenter1 = manager.enterChapter('ch01', backPersonal)
    expect(reenter1.isFresh).toBe(false)
    expect(reenter1.progress.stepIndex).toBe(3)
    expect(reenter1.snapshot.text).toBe('$echo world;')
    expect(reenter1.snapshot.features.cv01).toBe(true)
  })

  it('backs up and restores draft across replayChapter', () => {
    const manager = createSessionManager('$')
    manager.enterChapter('ch02', createDefaultSnapshot('$personal;'))
    const draft = createDefaultSnapshot('$write f edited;cat f;')
    manager.setChapterProgress('ch02', { stepIndex: 9, waitSatisfied: true })

    const replayed = manager.replayChapter('ch02', draft)
    expect(replayed.text).toBe('$')
    expect(manager.hasReplayBackup('ch02')).toBe(true)

    const restored = manager.restoreReplayBackup('ch02')
    expect(restored?.text).toBe('$write f edited;cat f;')
    expect(manager.enterChapter('ch02', null).progress).toEqual({
      stepIndex: 9,
      waitSatisfied: true,
    })
    expect(manager.hasReplayBackup('ch02')).toBe(false)
    expect(manager.restoreReplayBackup('ch02')).toBeNull()
  })

  it('preserves personal draft across intro replay, skip, and interrupt flows', () => {
    const manager = createSessionManager('$')
    manager.saveActive(createDefaultSnapshot('$echo kept;'))

    // replayIntro -> onIntroComplete passes null so the blank intro buffer does not overwrite personal
    manager.enterChapter('ch01', null)
    const backAfterIntro = manager.enterPersonal(createDefaultSnapshot('$echo hello;'))
    expect(backAfterIntro.text).toBe('$echo kept;')

    // replayIntro -> skipIntro restores stored personal draft
    const restored = manager.restorePersonal()
    expect(restored.text).toBe('$echo kept;')
    expect(manager.getActiveId()).toBe('personal')

    // Interrupting intro switches active session back to personal without mutating stored snapshot
    manager.enterChapter('ch01', restored)
    expect(manager.getActiveId()).toBe('ch01')
    manager.activatePersonal()
    expect(manager.getActiveId()).toBe('personal')
    manager.saveActive(createDefaultSnapshot('$hi'))
    expect(manager.restorePersonal().text).toBe('$hi')
  })
})

describe('getNextUncompletedChapter', () => {
  it('returns the first uncompleted chapter or null when all are done', () => {
    expect(getNextUncompletedChapter([])?.id).toBe('ch01')
    expect(getNextUncompletedChapter(['ch01'])?.id).toBe('ch02')
    expect(getNextUncompletedChapter(['ch01', 'ch02'])).toBeNull()
  })
})
