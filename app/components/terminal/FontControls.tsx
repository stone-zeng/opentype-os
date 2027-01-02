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
import { hasReplayConflictForVideo, isGroupModified } from '../../terminal/controls'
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

function ReplayAxisRow(props: {
  axis: 'HIST' | 'STEP'
  value: number
  readout: string
  hasBye: boolean
  byeMessage: string
  prevTitle: string
  nextTitle: string
  onChange: (value: number) => void
}) {
  const meta = AXIS_META[props.axis]
  const id = `axis-${props.axis.toLowerCase()}`
  const labelLower = meta.label.toLowerCase()

  return (
    <div class="flex w-full items-center gap-1 sm:gap-2">
      <label for={id} title={meta.label} class="text-fg shrink-0">
        {meta.tag} <span class="text-accent inline-block w-[2ch] text-right">{props.value}</span>
      </label>
      <Show
        when={!props.hasBye}
        fallback={<span class="text-fg-secondary flex-1 text-center">{props.byeMessage}</span>}
      >
        <span class="text-fg-muted hidden w-[6ch] sm:inline">{props.readout}</span>
        <button
          type="button"
          class="bar-button"
          disabled={props.value === meta.min}
          onClick={() => props.onChange(props.value - 1)}
          aria-label={`Decrease ${labelLower}`}
          title={props.prevTitle}
        >
          <MinusIcon class="size-3.5" />
        </button>
        <input
          id={id}
          type="range"
          min={meta.min}
          max={meta.max}
          step={meta.step}
          value={props.value}
          aria-label={`${meta.label} (${meta.tag})`}
          aria-valuetext={`${props.value} · ${props.readout}`}
          onInput={(event) => props.onChange(event.currentTarget.valueAsNumber)}
          class="bar-range h-7 w-0 min-w-0 flex-1 cursor-pointer rounded-sm focus-visible:outline-1"
        />
        <button
          type="button"
          class="bar-button"
          disabled={props.value === meta.max}
          onClick={() => props.onChange(props.value + 1)}
          aria-label={`Increase ${labelLower}`}
          title={props.nextTitle}
        >
          <PlusIcon class="size-3.5" />
        </button>
      </Show>
    </div>
  )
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

  const otherGroupModified = () =>
    CONTROL_GROUPS.some((group) => group.id !== props.activeGroup && groupModified(group.id))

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
          <Show when={otherGroupModified()}>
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
        <ReplayAxisRow
          axis="HIST"
          value={props.axes.HIST}
          readout={histReadout()}
          hasBye={props.hasBye}
          byeMessage="Remove bye; to use replay."
          prevTitle="Previous history position"
          nextTitle="Next history position"
          onChange={(value) => props.onSetAxis('HIST', value)}
        />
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

          <ReplayAxisRow
            axis="STEP"
            value={props.axes.STEP}
            readout={stepReadout()}
            hasBye={props.hasBye}
            byeMessage="Remove bye; to use step."
            prevTitle="Previous bytecode fetch"
            nextTitle="Next bytecode fetch"
            onChange={(value) => props.onSetAxis('STEP', value)}
          />
        </div>
      </Show>

      <Show when={props.activeGroup === 'cursor'}>
        <CursorPad x={props.axes.CURX} y={props.axes.CURY} onChange={props.onSetCursor} />
      </Show>

      <Show when={props.activeGroup === 'video'}>
        <div class="flex w-full flex-col gap-1.5">
          <Show when={hasReplayConflictForVideo(props.axes)}>
            <div class="flex flex-wrap items-center justify-between gap-2">
              <span class="text-warn text-2xs">Reset HIST/STEP to play video.</span>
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
