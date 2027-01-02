import { For, Show } from 'solid-js'
import {
  AXIS_META,
  CONTROL_GROUPS,
  DEBUG_VIEWS,
  MANUAL_LAYOUT_OPTIONS,
  type AxesState,
  type AxisTag,
  type ControlGroupId,
  type FeatureKey,
  type FeaturesState,
} from '../../data/controls'
import type { VideoSpec, VideoSpeed } from '../../data/videos'
import {
  hasNonDefaultControls,
  hasReplayConflictForVideo,
  isGroupModified,
} from '../../terminal/controls'
import type { ResolvedLayout } from '../../terminal/layout'
import {
  MinusIcon,
  PlayerPauseIcon,
  PlayerPlayIcon,
  PlusIcon,
  RefreshIcon,
  RepeatIcon,
} from '../icons'
import { CursorPad } from './CursorPad'

interface FontControlsProps {
  activeGroup: ControlGroupId
  axes: AxesState
  features: FeaturesState
  layout?: ResolvedLayout
  hasBye: boolean
  commandCount: number
  videoSpec: VideoSpec
  videoPlaying: boolean
  videoSpeed: VideoSpeed
  videoLoop: boolean
  onSelectGroup: (group: ControlGroupId) => void
  onSetAxis: (axis: AxisTag, value: number) => void
  onSetCursor: (x: number, y: number) => void
  onSetFeature: (feature: FeatureKey, value: boolean | string) => void
  onScrubTime: (value: number) => void
  onToggleVideoPlay: () => void
  onCycleVideoSpeed: () => void
  onToggleVideoLoop: () => void
  onRestoreReplayDefaults: () => void
  onResetGroup: (group: ControlGroupId) => void
  onResetAll: () => void
}

export function FontControls(props: FontControlsProps) {
  const hist = AXIS_META.HIST
  const step = AXIS_META.STEP
  const time = AXIS_META.TIME

  const histReadout = () => {
    if (props.axes.HIST === hist.min) return 'Boot'
    if (props.axes.HIST === hist.defaultValue || props.axes.HIST > props.commandCount) return 'Full'
    return 'Replay'
  }

  const stepReadout = () => {
    if (props.axes.STEP === step.min) return 'Start'
    if (props.axes.STEP === step.defaultValue) return 'Full'
    return 'Fetch'
  }

  const groupModified = (group: ControlGroupId) =>
    isGroupModified(group, props.axes, props.features)

  const anyModified = () => hasNonDefaultControls(props.axes, props.features)

  const layoutIgnoredReason = () => {
    if (!props.features.calt) return 'Ignored in single-line mode'
    if (props.features.debugView !== null) return 'Ignored in debugger view'
    return null
  }

  const manualOptionValue = (key: 'topGraphics' | 'compactRows' | 'wideCols') => {
    if (props.features.layoutMode === 'manual') return props.features.manual[key]
    return props.layout ? props.layout[key] : false
  }

  return (
    <div class="flex w-full flex-col gap-2">
      <div class="flex w-full flex-wrap items-center gap-1">
        <div role="tablist" aria-label="Control groups" class="flex flex-wrap items-center gap-1">
          <For each={CONTROL_GROUPS}>
            {(group) => {
              const selected = () => props.activeGroup === group.id
              const modified = () => groupModified(group.id)
              return (
                <button
                  type="button"
                  role="tab"
                  aria-selected={selected() ? 'true' : 'false'}
                  onClick={() => props.onSelectGroup(group.id)}
                  class="bar-button relative"
                >
                  <span>{group.label}</span>
                  <Show when={modified() && !selected()}>
                    <span
                      class="bg-accent absolute top-1 right-1 size-1.5 rounded-full"
                      aria-hidden="true"
                    />
                  </Show>
                </button>
              )
            }}
          </For>
        </div>

        <div class="ml-auto flex items-center gap-1">
          <button
            type="button"
            class="bar-button"
            disabled={!groupModified(props.activeGroup)}
            onClick={() => props.onResetGroup(props.activeGroup)}
            aria-label={`Reset ${props.activeGroup} controls`}
            title="Reset active group"
          >
            <RefreshIcon class="size-3.5" />
            <span class="hidden sm:inline">Reset</span>
          </button>
          <Show when={anyModified()}>
            <button
              type="button"
              class="bar-button text-fg-muted"
              onClick={() => props.onResetAll()}
              aria-label="Reset all font controls"
              title="Reset all axes and features (keeps commands)"
            >
              <span>Reset all</span>
            </button>
          </Show>
        </div>
      </div>

      <Show when={props.activeGroup === 'playback'}>
        <div class="flex w-full items-center gap-1 sm:gap-2">
          <label for="axis-hist" title="History" class="text-fg shrink-0">
            HIST <span class="text-accent inline-block w-[2ch] text-right">{props.axes.HIST}</span>
          </label>
          <Show
            when={!props.hasBye}
            fallback={
              <span class="text-fg-secondary flex-1 text-center">Remove bye; to use replay.</span>
            }
          >
            <span class="text-fg-muted hidden w-[6ch] sm:inline">{histReadout()}</span>
            <button
              type="button"
              class="bar-button"
              disabled={props.axes.HIST === hist.min}
              onClick={() => props.onSetAxis('HIST', props.axes.HIST - 1)}
              aria-label="Decrease history"
              title="Previous history position"
            >
              <MinusIcon class="size-3.5" />
            </button>
            <input
              id="axis-hist"
              type="range"
              min={hist.min}
              max={hist.max}
              step={hist.step}
              value={props.axes.HIST}
              aria-label="History (HIST)"
              aria-valuetext={`${props.axes.HIST} · ${histReadout()}`}
              onInput={(event) => props.onSetAxis('HIST', event.currentTarget.valueAsNumber)}
              class="bar-range h-7 w-0 min-w-0 flex-1 cursor-pointer rounded-sm focus-visible:outline-1"
            />
            <button
              type="button"
              class="bar-button"
              disabled={props.axes.HIST === hist.max}
              onClick={() => props.onSetAxis('HIST', props.axes.HIST + 1)}
              aria-label="Increase history"
              title="Next history position"
            >
              <PlusIcon class="size-3.5" />
            </button>
          </Show>
        </div>
      </Show>

      <Show when={props.activeGroup === 'debugger'}>
        <div class="flex w-full flex-col gap-1.5">
          <div
            role="radiogroup"
            aria-label="Debugger view"
            class="flex flex-wrap items-center gap-1"
          >
            <button
              type="button"
              role="radio"
              aria-checked={props.features.debugView === null ? 'true' : 'false'}
              onClick={() => props.onSetFeature('debugView', '')}
              class="bar-button"
            >
              Off
            </button>
            <For each={DEBUG_VIEWS}>
              {(view) => (
                <button
                  type="button"
                  role="radio"
                  aria-checked={props.features.debugView === view.value ? 'true' : 'false'}
                  onClick={() => props.onSetFeature('debugView', view.value)}
                  class="bar-button"
                >
                  <span>{view.label}</span>
                  <span class="text-fg-muted text-2xs">{view.value}</span>
                </button>
              )}
            </For>
          </div>

          <div class="flex w-full items-center gap-1 sm:gap-2">
            <label for="axis-step" title="Step" class="text-fg shrink-0">
              STEP{' '}
              <span class="text-accent inline-block w-[2ch] text-right">{props.axes.STEP}</span>
            </label>
            <Show
              when={!props.hasBye}
              fallback={
                <span class="text-fg-secondary flex-1 text-center">Remove bye; to use step.</span>
              }
            >
              <span class="text-fg-muted hidden w-[5ch] sm:inline">{stepReadout()}</span>
              <button
                type="button"
                class="bar-button"
                disabled={props.axes.STEP === step.min}
                onClick={() => props.onSetAxis('STEP', props.axes.STEP - 1)}
                aria-label="Decrease step"
                title="Previous bytecode fetch"
              >
                <MinusIcon class="size-3.5" />
              </button>
              <input
                id="axis-step"
                type="range"
                min={step.min}
                max={step.max}
                step={step.step}
                value={props.axes.STEP}
                aria-label="Step (STEP)"
                aria-valuetext={`${props.axes.STEP} · ${stepReadout()}`}
                onInput={(event) => props.onSetAxis('STEP', event.currentTarget.valueAsNumber)}
                class="bar-range h-7 w-0 min-w-0 flex-1 cursor-pointer rounded-sm focus-visible:outline-1"
              />
              <button
                type="button"
                class="bar-button"
                disabled={props.axes.STEP === step.max}
                onClick={() => props.onSetAxis('STEP', props.axes.STEP + 1)}
                aria-label="Increase step"
                title="Next bytecode fetch"
              >
                <PlusIcon class="size-3.5" />
              </button>
            </Show>
          </div>
        </div>
      </Show>

      <Show when={props.activeGroup === 'cursor'}>
        <CursorPad x={props.axes.CURX} y={props.axes.CURY} onChange={props.onSetCursor} />
      </Show>

      <Show when={props.activeGroup === 'video'}>
        <div class="flex w-full flex-col gap-1.5">
          <Show when={hasReplayConflictForVideo(props.axes)}>
            <div class="flex flex-wrap items-center justify-between gap-2">
              <span class="text-warn text-2xs">
                HIST / STEP is paused away from defaults and may hide video frames.
              </span>
              <button
                type="button"
                class="bar-button text-accent"
                onClick={() => props.onRestoreReplayDefaults()}
              >
                Restore defaults
              </button>
            </div>
          </Show>

          <div class="flex w-full items-center gap-1 sm:gap-2">
            <button
              type="button"
              class="bar-button text-fg"
              onClick={() => props.onToggleVideoPlay()}
              aria-label={props.videoPlaying ? 'Pause video' : 'Play video'}
              title={props.videoPlaying ? 'Pause (10 fps)' : 'Play (10 fps)'}
            >
              <Show when={props.videoPlaying} fallback={<PlayerPlayIcon class="size-3.5" />}>
                <PlayerPauseIcon class="size-3.5" />
              </Show>
            </button>
            <label for="axis-time" title="Timeline" class="text-fg shrink-0">
              TIME{' '}
              <span class="text-accent inline-block w-[5ch] text-right">
                {props.axes.TIME.toFixed(1)}
              </span>
            </label>
            <span class="text-fg-muted hidden shrink-0 md:inline">
              {props.videoSpec.label} · {props.videoSpec.durationSec}s
            </span>
            <input
              id="axis-time"
              type="range"
              min={time.min}
              max={time.max}
              step={time.step}
              value={props.axes.TIME}
              aria-label="Timeline (TIME)"
              onInput={(event) => props.onScrubTime(event.currentTarget.valueAsNumber)}
              class="bar-range h-7 w-0 min-w-0 flex-1 cursor-pointer rounded-sm focus-visible:outline-1"
            />
            <button
              type="button"
              class="bar-button"
              onClick={() => props.onCycleVideoSpeed()}
              aria-label={`Playback speed ${props.videoSpeed}x`}
              title="Toggle playback speed"
            >
              {props.videoSpeed}×
            </button>
            <button
              type="button"
              class="bar-button"
              aria-pressed={props.videoLoop ? 'true' : 'false'}
              onClick={() => props.onToggleVideoLoop()}
              aria-label="Toggle loop"
              title="Loop playback"
            >
              <RepeatIcon class="size-3.5" />
            </button>
          </div>
        </div>
      </Show>

      <Show when={props.activeGroup === 'display'}>
        <div class="flex w-full flex-col gap-1.5">
          <div class="flex flex-wrap items-center gap-1">
            <button
              type="button"
              class="bar-button"
              aria-pressed={props.features.calt ? 'true' : 'false'}
              onClick={() => props.onSetFeature('calt', !props.features.calt)}
            >
              <span>Multiline</span>
              <span class="text-fg-muted text-2xs">calt</span>
            </button>
            <button
              type="button"
              class="bar-button"
              aria-pressed={props.features.cv01 ? 'true' : 'false'}
              onClick={() => props.onSetFeature('cv01', !props.features.cv01)}
            >
              <span>Hide cursor</span>
              <span class="text-fg-muted text-2xs">cv01</span>
            </button>
          </div>

          <div class="flex flex-wrap items-center gap-1">
            <div role="radiogroup" aria-label="Layout mode" class="flex items-center gap-1">
              <button
                type="button"
                role="radio"
                aria-checked={props.features.layoutMode === 'auto' ? 'true' : 'false'}
                onClick={() => props.onSetFeature('layoutMode', 'auto')}
                class="bar-button"
              >
                Auto
              </button>
              <button
                type="button"
                role="radio"
                aria-checked={props.features.layoutMode === 'manual' ? 'true' : 'false'}
                onClick={() => props.onSetFeature('layoutMode', 'manual')}
                class="bar-button"
              >
                Manual
              </button>
            </div>
            <span class="bg-edge mx-1 h-3.5 w-px" aria-hidden="true" />
            <For each={MANUAL_LAYOUT_OPTIONS}>
              {(option) => (
                <button
                  type="button"
                  class="bar-button"
                  disabled={Boolean(layoutIgnoredReason())}
                  aria-pressed={manualOptionValue(option.key) ? 'true' : 'false'}
                  onClick={() => props.onSetFeature(option.key, !manualOptionValue(option.key))}
                >
                  <span>{option.label}</span>
                  <span class="text-fg-muted text-2xs">{option.tag}</span>
                </button>
              )}
            </For>
            <Show when={layoutIgnoredReason()}>
              {(reason) => <span class="text-warn text-2xs ml-1">{reason()}</span>}
            </Show>
          </div>
        </div>
      </Show>
    </div>
  )
}
