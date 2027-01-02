import { For, Show, createEffect, createSignal } from 'solid-js'
import { QUICK_EXAMPLES, type QuickExample } from '../../data/examples'
import { GUIDE_CHAPTERS, getChapterById, getNextChapterId } from '../../guide/chapters'
import { GUIDE_COPY } from '../../guide/copy'
import type { GuideRunState } from '../../guide/types'
import { CheckIcon, RefreshIcon } from '../icons'

interface GuideBarProps {
  activeChapterId: string | null
  completedIds: readonly string[]
  canRestoreDraft: boolean
  onSelectChapter: (id: string) => void
  onSelectExample: (example: QuickExample) => void
  onReplayIntro: () => void
  onReplayChapter: () => void
  onRestoreDraft: () => void
  onExit: () => void
}

export function GuideBar(props: GuideBarProps) {
  const completedCount = () =>
    GUIDE_CHAPTERS.filter((chapter) => props.completedIds.includes(chapter.id)).length

  return (
    <div class="flex w-full flex-col gap-2">
      <div class="flex w-full flex-wrap items-center gap-1">
        <span class="text-fg-muted px-2">
          Chapters {completedCount()}/{GUIDE_CHAPTERS.length}
        </span>
        <div class="ml-auto flex flex-wrap items-center gap-1">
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
      </div>

      <div class="grid w-full grid-cols-2 gap-1 sm:grid-cols-3 lg:grid-cols-4">
        <For each={GUIDE_CHAPTERS}>
          {(chapter) => (
            <button
              type="button"
              class="bar-button justify-start"
              aria-current={props.activeChapterId === chapter.id ? 'step' : undefined}
              onClick={() => props.onSelectChapter(chapter.id)}
            >
              <span class="text-fg-muted">{chapter.number}</span>
              <span class="truncate">{GUIDE_COPY[chapter.titleKey]}</span>
              <Show when={props.completedIds.includes(chapter.id)}>
                <CheckIcon class="text-success ml-auto size-3.5 shrink-0" />
                <span class="sr-only">Completed</span>
              </Show>
            </button>
          )}
        </For>
      </div>

      <Show when={!props.activeChapterId}>
        <div class="border-edge flex w-full flex-wrap items-center gap-1 border-t pt-2">
          <span class="text-fg-muted px-2">Examples</span>
          <For each={QUICK_EXAMPLES}>
            {(example) => (
              <button
                type="button"
                class="bar-button"
                title={example.description}
                onClick={() => props.onSelectExample(example)}
              >
                {example.label}
              </button>
            )}
          </For>
        </div>
      </Show>
    </div>
  )
}

interface GuidePromptProps {
  state: GuideRunState
  text: string
  onLoadSnippet: (command: string, options?: { resetCursor?: boolean }) => void
  onNext: () => void
  onSkipIntro: () => void
  onPause: () => void
}

export function GuidePrompt(props: GuidePromptProps) {
  const [hintOpen, setHintOpen] = createSignal(false)

  const chapter = () => getChapterById(props.state.chapterId ?? '')
  const intro = () => props.state.mode === 'intro'
  const waitKey = () => props.state.waitingStep?.key
  const isRadar = () => /\bgame\s+radar\b/.test(props.text)

  createEffect(
    () => `${props.state.chapterId ?? ''}:${isRadar()}`,
    () => {
      setHintOpen(false)
    },
  )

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
        <div class="ml-auto flex shrink-0 items-center gap-1">
          <Show when={waitKey() === 'ch08.done' && !props.text.includes('chrome nope.xyz')}>
            <button
              type="button"
              class="bar-button"
              onClick={() => props.onLoadSnippet('$chrome nope.xyz;')}
            >
              Try 404 Dino
            </button>
          </Show>
          <Show when={waitKey() === 'ch09.aimBow'}>
            <Show when={!isRadar()}>
              <button
                type="button"
                class="bar-button text-fg-muted"
                aria-expanded={hintOpen() ? 'true' : 'false'}
                title="Toggle bullseye coordinates"
                onClick={() => setHintOpen((open) => !open)}
              >
                {hintOpen() ? 'CURX 210 · CURY 190' : 'Hint'}
              </button>
            </Show>
            <button
              type="button"
              class="bar-button"
              onClick={() =>
                props.onLoadSnippet(isRadar() ? '$game bow 42;' : '$game radar 42;', {
                  resetCursor: true,
                })
              }
            >
              {isRadar() ? 'Try bow' : 'Try radar'}
            </button>
          </Show>
          <button
            type="button"
            class={props.state.waitSatisfied ? 'bar-button text-accent' : 'bar-button'}
            onClick={() => {
              if (intro()) props.onSkipIntro()
              else if (props.state.running) props.onPause()
              else props.onNext()
            }}
          >
            {action()}
          </button>
        </div>
      </div>
    </Show>
  )
}
