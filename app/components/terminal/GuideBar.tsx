import { Show } from 'solid-js'
import { GUIDE_CHAPTERS, getChapterById, getNextChapterId } from '../../guide/chapters'
import { GUIDE_COPY } from '../../guide/copy'
import type { GuideRunState } from '../../guide/types'
import { CheckIcon, RefreshIcon } from '../icons'

interface GuideBarProps {
  activeChapterId: string | null
  completedIds: readonly string[]
  canRestoreDraft: boolean
  onSelectChapter: (id: string) => void
  onReplayIntro: () => void
  onReplayChapter: () => void
  onRestoreDraft: () => void
  onExit: () => void
}

export function GuideBar(props: GuideBarProps) {
  return (
    <>
      <div class="flex flex-wrap items-center sm:gap-1">
        {GUIDE_CHAPTERS.map((chapter) => (
          <button
            type="button"
            class="bar-button"
            aria-current={props.activeChapterId === chapter.id ? 'step' : undefined}
            onClick={() => props.onSelectChapter(chapter.id)}
          >
            <span class="text-fg-muted">{chapter.number}</span>
            {GUIDE_COPY[chapter.titleKey]}
            <Show when={props.completedIds.includes(chapter.id)}>
              <CheckIcon class="text-success size-3.5" />
              <span class="sr-only">Completed</span>
            </Show>
          </button>
        ))}
      </div>
      <div class="flex flex-wrap items-center sm:ml-auto sm:gap-1">
        <button type="button" class="bar-button" onClick={props.onReplayIntro}>
          Replay intro
        </button>
        <Show when={props.activeChapterId}>
          <Show when={props.canRestoreDraft}>
            <button type="button" class="bar-button" onClick={props.onRestoreDraft}>
              Restore draft
            </button>
          </Show>
          <button
            type="button"
            class="bar-button"
            onClick={props.onReplayChapter}
            aria-label="Replay chapter"
            title="Replay chapter"
          >
            <RefreshIcon class="size-3.5" />
            Replay
          </button>
          <button type="button" class="bar-button" onClick={props.onExit}>
            Exit guide
          </button>
        </Show>
      </div>
    </>
  )
}

interface GuidePromptProps {
  state: GuideRunState
  onNext: () => void
  onSkipIntro: () => void
  onPause: () => void
}

export function GuidePrompt(props: GuidePromptProps) {
  const chapter = () => getChapterById(props.state.chapterId ?? '')
  const intro = () => props.state.mode === 'intro'
  const message = () => {
    const key = props.state.messageKey
    if (props.state.running && !intro()) return GUIDE_COPY[chapter()!.titleKey]
    return key ? GUIDE_COPY[key] : ''
  }
  const action = () => {
    if (intro()) return 'Skip'
    if (props.state.running) return 'Pause'
    const current = chapter()!
    if (props.state.stepIndex === current.steps.length - 1) {
      return getNextChapterId(current.id) ? 'Next chapter' : 'Finish'
    }
    return props.state.waitSatisfied || props.state.interrupted ? 'Next' : 'Skip'
  }

  return (
    <Show when={props.state.mode !== 'idle'}>
      <div class="bar-prompt">
        <Show when={chapter()}>
          <span class="text-fg-muted">
            {chapter()!.number}/{String(GUIDE_CHAPTERS.length).padStart(2, '0')}
          </span>
        </Show>
        <span class="text-fg min-w-0" aria-live="polite">
          {message()}
        </span>
        <button
          type="button"
          class={
            props.state.waitSatisfied ? 'bar-button text-accent ml-auto' : 'bar-button ml-auto'
          }
          onClick={() => {
            if (intro()) props.onSkipIntro()
            else if (props.state.running) props.onPause()
            else props.onNext()
          }}
        >
          {action()}
        </button>
      </div>
    </Show>
  )
}
