import { Show } from 'solid-js'
import {
  BrandBilibiliIcon,
  BrandGithubIcon,
  BrandXIcon,
  CodeIcon,
  CornerDownLeftIcon,
} from '../icons'
// import { ThemeToggle } from './ThemeToggle'

const LINKS = [
  {
    href: 'https://github.com/stone-zeng/opentype-os',
    label: 'GitHub',
    icon: BrandGithubIcon,
  },
  {
    href: 'https://x.com/xiangdong_zeng/status/2136542240889774455',
    label: 'X',
    icon: BrandXIcon,
  },
  {
    href: 'https://www.bilibili.com/video/BV1aYSLzzEJo',
    label: 'Bilibili',
    icon: BrandBilibiliIcon,
  },
] as const

interface StatusBarProps {
  hasNonAscii: boolean
  sourceOpen: boolean
  onToggleSource: () => void
  onSubmit: () => void
}

export function StatusBar(props: StatusBarProps) {
  return (
    <footer
      data-source-open={props.sourceOpen ? '' : undefined}
      class="border-edge bg-surface text-fg-muted flex h-9 shrink-0 items-center justify-between gap-3 border-t px-3 text-xs transition-colors duration-150 data-source-open:border-transparent sm:px-4"
    >
      <div class="flex min-w-0 items-center gap-2">
        <span class="min-w-0 truncate">&copy; 2026&ndash;2027 Xiangdong Zeng</span>
        <Show when={props.hasNonAscii && !props.sourceOpen}>
          <span
            class="text-warn shrink-0"
            title="OpenType OS commands support printable ASCII (0x20–0x7E)"
          >
            ASCII only
          </span>
        </Show>
      </div>
      <div class="flex shrink-0 items-center gap-1">
        <Show when={!props.sourceOpen}>
          <button
            type="button"
            onMouseDown={(event) => event.preventDefault()}
            onClick={() => props.onSubmit()}
            aria-label="Submit command"
            title="Submit command (;)"
            class="hover:bg-subtle hover:text-fg inline-flex size-7 cursor-pointer items-center justify-center rounded transition-colors duration-150 sm:hidden"
          >
            <CornerDownLeftIcon class="size-3.5" />
          </button>
        </Show>
        <button
          type="button"
          onClick={() => props.onToggleSource()}
          aria-pressed={props.sourceOpen ? 'true' : 'false'}
          aria-label="Toggle source editor"
          title="Toggle source editor"
          class="hover:bg-subtle hover:text-fg aria-pressed:bg-subtle aria-pressed:text-fg inline-flex h-7 cursor-pointer items-center gap-1.5 rounded px-2 transition-colors duration-150"
        >
          <CodeIcon class="size-3.5" />
          <span class="hidden sm:inline">Source</span>
        </button>
        <span class="bg-edge mx-1 h-3.5 w-px" aria-hidden="true" />
        {/* <ThemeToggle /> */}
        {LINKS.map(({ href, label, icon: Icon }) => (
          <a
            href={href}
            target="_blank"
            rel="noopener noreferrer"
            aria-label={label}
            title={label}
            class="hover:bg-subtle hover:text-fg inline-flex size-7 items-center justify-center rounded transition-colors duration-150"
          >
            <Icon />
          </a>
        ))}
      </div>
    </footer>
  )
}
