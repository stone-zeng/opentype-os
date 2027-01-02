import { Show } from 'solid-js'
import { AXIS_META } from '../../data/controls'
import { MinusIcon, PlusIcon, RefreshIcon } from '../icons'

interface FontControlsProps {
  history: number
  hasBye: boolean
  commandCount: number
  onChange: (value: number) => void
  onReset: () => void
}

export function FontControls(props: FontControlsProps) {
  const hist = AXIS_META.HIST
  const readout = () => {
    if (props.history === hist.min) return 'Boot'
    if (props.history === hist.defaultValue || props.history > props.commandCount) return 'Full'
    return 'Replay'
  }

  return (
    <div class="flex w-full items-center gap-1 sm:gap-2">
      <label for="axis-hist" title="History" class="text-fg">
        HIST <span class="text-accent inline-block w-[2ch] text-right">{props.history}</span>
      </label>
      <Show
        when={!props.hasBye}
        fallback={
          <span class="text-fg-secondary flex-1 text-center">Remove bye; to use replay.</span>
        }
      >
        <span class="text-fg-muted hidden w-[6ch] sm:inline">{readout()}</span>
        <button
          type="button"
          class="bar-button"
          disabled={props.history === hist.min}
          onClick={() => props.onChange(props.history - 1)}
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
          value={props.history}
          aria-label="History (HIST)"
          aria-valuetext={`${props.history} · ${readout()}`}
          onInput={(event) => props.onChange(event.currentTarget.valueAsNumber)}
          class="bar-range h-7 w-0 min-w-0 flex-1 cursor-pointer rounded-sm focus-visible:outline-1"
        />
        <button
          type="button"
          class="bar-button"
          disabled={props.history === hist.max}
          onClick={() => props.onChange(props.history + 1)}
          aria-label="Increase history"
          title="Next history position"
        >
          <PlusIcon class="size-3.5" />
        </button>
      </Show>
      <button
        type="button"
        class="bar-button"
        disabled={props.history === hist.defaultValue}
        onClick={props.onReset}
        aria-label="Reset playback controls"
        title="Reset history"
      >
        <RefreshIcon class="size-3.5" />
        <span class="hidden sm:inline">Reset</span>
      </button>
    </div>
  )
}
