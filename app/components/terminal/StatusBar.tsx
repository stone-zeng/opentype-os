import type { JSX } from '@solidjs/web'
import { createEffect, Show } from 'solid-js'
import type { StatusSummaryItem } from '../../terminal/controls'
import type { FontLoadStatus } from '../../terminal/fontLoader'
import {
  AdjustmentsHorizontalIcon,
  BookIcon,
  BrandBilibiliIcon,
  BrandGithubIcon,
  BrandXIcon,
  ChevronDownIcon,
  CodeIcon,
  CornerDownLeftIcon,
} from '../icons'
import { ThemeToggle } from './ThemeToggle'

const LINKS = [
  { href: 'https://github.com/stone-zeng/opentype-os', label: 'GitHub', icon: BrandGithubIcon },
  { href: 'https://x.com/xiangdong_zeng/status/2136542240889774455', label: 'X', icon: BrandXIcon },
  {
    href: 'https://www.bilibili.com/video/BV1aYSLzzEJo',
    label: 'Bilibili',
    icon: BrandBilibiliIcon,
  },
] as const

const TOOLS = [
  { id: 'guide', label: 'Guide', icon: BookIcon },
  { id: 'controls', label: 'Controls', icon: AdjustmentsHorizontalIcon },
  { id: 'source', label: 'Source', icon: CodeIcon },
] as const

export type Panel = 'about' | (typeof TOOLS)[number]['id']

interface StatusBarProps {
  panel: Panel | null
  hasNonAscii: boolean
  summaryItems: readonly StatusSummaryItem[]
  fontStatus: FontLoadStatus
  onRetryFont: () => void
  onToggle: (panel: Panel) => void
  onSubmit: () => void
  prompt: JSX.Element
  children: JSX.Element
}

export function BarPanel(props: {
  id: Panel
  active: Panel | null
  label: string
  children: JSX.Element
}) {
  let panel!: HTMLElement
  createEffect(
    () => props.active === props.id,
    (open) => {
      if (open && document.activeElement?.matches('button:focus-visible')) {
        const target =
          panel.querySelector('input') ?? panel.querySelector<HTMLElement>('a, button:enabled')
        target?.focus({ preventScroll: true })
      }
    },
  )
  return (
    <section
      ref={(el) => (panel = el)}
      id={`panel-${props.id}`}
      aria-label={props.label}
      aria-hidden={props.active === props.id ? undefined : 'true'}
      inert={props.active !== props.id}
      class="bar-panel"
    >
      {props.children}
    </section>
  )
}

export function StatusBar(props: StatusBarProps) {
  const params = () =>
    props.summaryItems
      .filter((item) => item.kind === 'param')
      .map((item) => item.label)
      .join('  ')
  const grid = () => props.summaryItems.find((item) => item.kind === 'grid')?.label
  return (
    <footer class="bg-surface text-fg-secondary relative shrink-0 text-xs tabular-nums">
      <div class="bar-panels" data-open={props.panel !== null ? '' : undefined}>
        <BarPanel id="about" active={props.panel} label="About OpenType OS">
          <span class="mr-auto max-sm:basis-full">&copy; 2026–2027 Xiangdong Zeng</span>
          <div class="flex items-center sm:gap-1">
            {LINKS.map(({ href, label, icon: Icon }) => (
              <a
                href={href}
                target="_blank"
                rel="noopener noreferrer"
                aria-label={label}
                title={label}
                class="bar-button"
              >
                <Icon class="size-4 sm:hidden" />
                <span class="hidden sm:inline">{label}</span>
              </a>
            ))}
          </div>
          <ThemeToggle />
        </BarPanel>
        {props.children}
      </div>
      <div class="bar-line">
        <button
          type="button"
          class="bar-button text-fg gap-1"
          aria-label="About OpenType OS"
          aria-expanded={props.panel === 'about' ? 'true' : 'false'}
          aria-controls="panel-about"
          onClick={() => props.onToggle('about')}
        >
          <span>
            <span class="bar-name">OpenType </span>OS
          </span>
          <ChevronDownIcon class={props.panel === 'about' ? 'size-3' : 'size-3 rotate-180'} />
        </button>
        <div class="bar-status flex min-w-0 items-center gap-2 whitespace-nowrap">
          <Show when={props.fontStatus === 'slow' || props.fontStatus === 'error'}>
            <button type="button" class="bar-button text-danger" onClick={props.onRetryFont}>
              Retry font
            </button>
          </Show>
          <Show when={props.hasNonAscii}>
            <span
              role="status"
              class="text-warn"
              title="OpenType OS commands support printable ASCII (0x20–0x7E)"
            >
              ASCII only
            </span>
          </Show>
          <Show
            when={!props.hasNonAscii && props.fontStatus === 'ready' && props.panel !== 'controls'}
          >
            <Show when={params()} fallback={<span class="bar-grid text-fg-muted">{grid()}</span>}>
              <span class="bar-param text-accent truncate whitespace-pre" title={params()}>
                {params()}
              </span>
            </Show>
          </Show>
        </div>
        {props.prompt}
        <div class="ml-auto flex shrink-0 items-center sm:gap-1">
          <Show when={props.panel !== 'source'}>
            <button
              type="button"
              onMouseDown={(event) => event.preventDefault()}
              onClick={props.onSubmit}
              aria-label="Submit command"
              title="Submit command (;)"
              class="bar-button sm:hidden"
            >
              <CornerDownLeftIcon class="size-4" />
            </button>
          </Show>
          {TOOLS.map(({ id, label, icon: Icon }) => (
            <button
              type="button"
              class="bar-button"
              aria-controls={`panel-${id}`}
              aria-expanded={props.panel === id ? 'true' : 'false'}
              aria-label={label}
              title={label}
              onClick={() => props.onToggle(id)}
            >
              <Icon class="size-4" />
              <span class="hidden sm:inline">{label}</span>
            </button>
          ))}
        </div>
      </div>
    </footer>
  )
}
