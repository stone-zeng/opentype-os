import type { GuideChapter } from './types'

export const INTRO_TEXT = 'This terminal runs inside a font.'

export const GUIDE_CHAPTERS: readonly GuideChapter[] = [
  {
    id: 'ch01',
    number: '01',
    titleKey: 'ch01.title',
    steps: [
      { kind: 'replace', text: '$' },
      { kind: 'type', text: 'echo hello' },
      { kind: 'awaitExecute', key: 'ch01.runEcho' },
      { kind: 'awaitEdit', key: 'ch01.editHello', match: 'changed' },
      { kind: 'type', text: 'calc 3 + 2', ensureTerminated: true },
      { kind: 'awaitExecute', key: 'ch01.runCalc' },
      { kind: 'suggest', key: 'ch01.done' },
    ],
  },
  {
    id: 'ch02',
    number: '02',
    titleKey: 'ch02.title',
    steps: [
      { kind: 'replace', text: '$' },
      { kind: 'type', text: 'write f hi' },
      { kind: 'execute' },
      { kind: 'type', text: 'cat f' },
      { kind: 'execute' },
      { kind: 'openPanel', panel: 'playback' },
      { kind: 'awaitAxis', key: 'ch02.rewind', axis: 'HIST', target: 1, op: 'lte' },
      { kind: 'awaitAxis', key: 'ch02.restore', axis: 'HIST', target: 33, op: 'eq' },
      { kind: 'openPanel', panel: 'source' },
      { kind: 'awaitEdit', key: 'ch02.editFirst', match: 'changed' },
      { kind: 'suggest', key: 'ch02.done' },
    ],
  },
]

export function getChapterById(id: string): GuideChapter | undefined {
  return GUIDE_CHAPTERS.find((chapter) => chapter.id === id)
}

export function getNextChapterId(id: string): string | null {
  const index = GUIDE_CHAPTERS.findIndex((chapter) => chapter.id === id)
  if (index === -1 || index + 1 >= GUIDE_CHAPTERS.length) return null
  return GUIDE_CHAPTERS[index + 1].id
}

export function getNextUncompletedChapter(completedIds: readonly string[]): GuideChapter | null {
  return GUIDE_CHAPTERS.find((chapter) => !completedIds.includes(chapter.id)) ?? null
}
