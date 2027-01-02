import { DEFAULT_AXES, DEFAULT_FEATURES, cloneAxes, cloneFeatures } from '../data/controls'
import type { GuideRunState, SessionSnapshot } from './types'

export const INTRO_SEEN_STORAGE_KEY = 'opentype-os:intro-seen'
export const COMPLETED_CHAPTERS_STORAGE_KEY = 'opentype-os:completed-chapters'

export function readIntroSeen(storage?: Pick<Storage, 'getItem'> | null): boolean {
  try {
    return storage?.getItem(INTRO_SEEN_STORAGE_KEY) === '1'
  } catch {
    return false
  }
}

export function writeIntroSeen(
  seen: boolean,
  storage?: Pick<Storage, 'setItem' | 'removeItem'> | null,
): void {
  try {
    if (!storage) return
    if (seen) {
      storage.setItem(INTRO_SEEN_STORAGE_KEY, '1')
    } else {
      storage.removeItem(INTRO_SEEN_STORAGE_KEY)
    }
  } catch {
    // Ignore storage errors in restricted contexts.
  }
}

export function readCompletedChapters(storage?: Pick<Storage, 'getItem'> | null): string[] {
  try {
    const raw = storage?.getItem(COMPLETED_CHAPTERS_STORAGE_KEY)
    if (!raw) return []
    const parsed: unknown = JSON.parse(raw)
    if (!Array.isArray(parsed)) return []
    return parsed.filter((item): item is string => typeof item === 'string')
  } catch {
    return []
  }
}

export function writeCompletedChapters(
  ids: readonly string[],
  storage?: Pick<Storage, 'setItem'> | null,
): void {
  try {
    if (!storage) return
    storage.setItem(COMPLETED_CHAPTERS_STORAGE_KEY, JSON.stringify([...new Set(ids)]))
  } catch {
    // Ignore storage errors in restricted contexts.
  }
}

export function createDefaultSnapshot(text = '$'): SessionSnapshot {
  return {
    text,
    selection: { start: text.length, end: text.length },
    axes: cloneAxes(DEFAULT_AXES),
    features: cloneFeatures(DEFAULT_FEATURES),
  }
}

export function cloneSnapshot(snapshot: SessionSnapshot): SessionSnapshot {
  return {
    text: snapshot.text,
    selection: { start: snapshot.selection.start, end: snapshot.selection.end },
    axes: cloneAxes(snapshot.axes),
    features: cloneFeatures(snapshot.features),
  }
}

type ChapterProgress = Pick<GuideRunState, 'stepIndex' | 'waitSatisfied'>
const INITIAL_PROGRESS: ChapterProgress = { stepIndex: 0, waitSatisfied: false }

export interface SessionManager {
  getActiveId: () => string
  saveActive: (snapshot: SessionSnapshot) => void
  activatePersonal: () => void
  restorePersonal: () => SessionSnapshot
  enterPersonal: (currentSnapshot: SessionSnapshot) => SessionSnapshot
  enterChapter: (
    chapterId: string,
    currentSnapshot: SessionSnapshot | null,
  ) => { snapshot: SessionSnapshot; isFresh: boolean; progress: ChapterProgress }
  replayChapter: (chapterId: string, currentSnapshot: SessionSnapshot) => SessionSnapshot
  hasReplayBackup: (chapterId: string) => boolean
  restoreReplayBackup: (chapterId: string) => SessionSnapshot | null
  setChapterProgress: (chapterId: string, progress: ChapterProgress) => void
}

export function createSessionManager(initialPersonalText = '$'): SessionManager {
  let activeId = 'personal'
  const sessions = new Map<string, SessionSnapshot>([
    ['personal', createDefaultSnapshot(initialPersonalText)],
  ])
  const replayBackups = new Map<string, { snapshot: SessionSnapshot; progress: ChapterProgress }>()
  const chapterProgress = new Map<string, ChapterProgress>()

  const getPersonal = (): SessionSnapshot =>
    cloneSnapshot(sessions.get('personal') ?? createDefaultSnapshot(initialPersonalText))

  return {
    getActiveId: () => activeId,
    saveActive: (snapshot) => {
      sessions.set(activeId, cloneSnapshot(snapshot))
    },
    activatePersonal: () => {
      activeId = 'personal'
    },
    restorePersonal: () => {
      activeId = 'personal'
      return getPersonal()
    },
    enterPersonal: (currentSnapshot) => {
      sessions.set(activeId, cloneSnapshot(currentSnapshot))
      activeId = 'personal'
      return getPersonal()
    },
    enterChapter: (chapterId, currentSnapshot) => {
      if (currentSnapshot) {
        sessions.set(activeId, cloneSnapshot(currentSnapshot))
      }
      activeId = chapterId
      const existing = sessions.get(chapterId)
      if (existing) {
        return {
          snapshot: cloneSnapshot(existing),
          isFresh: false,
          progress: chapterProgress.get(chapterId) ?? INITIAL_PROGRESS,
        }
      }
      const fresh = createDefaultSnapshot('$')
      sessions.set(chapterId, cloneSnapshot(fresh))
      chapterProgress.set(chapterId, INITIAL_PROGRESS)
      return {
        snapshot: fresh,
        isFresh: true,
        progress: INITIAL_PROGRESS,
      }
    },
    replayChapter: (chapterId, currentSnapshot) => {
      replayBackups.set(chapterId, {
        snapshot: cloneSnapshot(currentSnapshot),
        progress: chapterProgress.get(chapterId) ?? INITIAL_PROGRESS,
      })
      const fresh = createDefaultSnapshot('$')
      sessions.set(chapterId, cloneSnapshot(fresh))
      chapterProgress.set(chapterId, INITIAL_PROGRESS)
      activeId = chapterId
      return fresh
    },
    hasReplayBackup: (chapterId) => replayBackups.has(chapterId),
    restoreReplayBackup: (chapterId) => {
      const backup = replayBackups.get(chapterId)
      if (!backup) return null
      replayBackups.delete(chapterId)
      sessions.set(chapterId, backup.snapshot)
      chapterProgress.set(chapterId, backup.progress)
      activeId = chapterId
      return cloneSnapshot(backup.snapshot)
    },
    setChapterProgress: (chapterId, { stepIndex, waitSatisfied }) => {
      chapterProgress.set(chapterId, { stepIndex, waitSatisfied })
    },
  }
}
