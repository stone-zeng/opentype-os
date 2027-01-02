import type { JSX } from '@solidjs/web'

interface IconProps {
  class?: string
}

function TablerIcon(props: IconProps & { children: JSX.Element }) {
  return (
    <svg
      class={props.class ?? 'size-4'}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      stroke-width="1.75"
      stroke-linecap="round"
      stroke-linejoin="round"
      aria-hidden="true"
    >
      {props.children}
    </svg>
  )
}

export function DeviceDesktopIcon(props: IconProps) {
  return (
    <TablerIcon class={props.class}>
      <path d="M3 5a1 1 0 0 1 1 -1h16a1 1 0 0 1 1 1v10a1 1 0 0 1 -1 1h-16a1 1 0 0 1 -1 -1v-10" />
      <path d="M7 20h10" />
      <path d="M9 16v4" />
      <path d="M15 16v4" />
    </TablerIcon>
  )
}

export function SunIcon(props: IconProps) {
  return (
    <TablerIcon class={props.class}>
      <path d="M8 12a4 4 0 1 0 8 0a4 4 0 1 0 -8 0" />
      <path d="M3 12h1m8 -9v1m8 8h1m-9 8v1m-6.4 -15.4l.7 .7m12.1 -.7l-.7 .7m0 11.4l.7 .7m-12.1 -.7l-.7 .7" />
    </TablerIcon>
  )
}

export function MoonIcon(props: IconProps) {
  return (
    <TablerIcon class={props.class}>
      <path d="M12 3c.132 0 .263 0 .393 0a7.5 7.5 0 0 0 7.92 12.446a9 9 0 1 1 -8.313 -12.454l0 .008" />
    </TablerIcon>
  )
}

export function BrandGithubIcon(props: IconProps) {
  return (
    <TablerIcon class={props.class}>
      <path d="M9 19c-4.3 1.4 -4.3 -2.5 -6 -3m12 5v-3.5c0 -1 .1 -1.4 -.5 -2c2.8 -.3 5.5 -1.4 5.5 -6a4.6 4.6 0 0 0 -1.3 -3.2a4.2 4.2 0 0 0 -.1 -3.2s-1.1 -.3 -3.5 1.3a12.3 12.3 0 0 0 -6.2 0c-2.4 -1.6 -3.5 -1.3 -3.5 -1.3a4.2 4.2 0 0 0 -.1 3.2a4.6 4.6 0 0 0 -1.3 3.2c0 4.6 2.7 5.7 5.5 6c-.6 .6 -.6 1.2 -.5 2v3.5" />
    </TablerIcon>
  )
}

export function BrandXIcon(props: IconProps) {
  return (
    <TablerIcon class={props.class}>
      <path d="M4 4l11.733 16h4.267l-11.733 -16z" />
      <path d="M4 20l6.768 -6.768m2.46 -2.46l6.772 -6.772" />
    </TablerIcon>
  )
}

export function BrandBilibiliIcon(props: IconProps) {
  return (
    <TablerIcon class={props.class}>
      <path d="M3 10a4 4 0 0 1 4 -4h10a4 4 0 0 1 4 4v6a4 4 0 0 1 -4 4h-10a4 4 0 0 1 -4 -4v-6" />
      <path d="M8 3l2 3" />
      <path d="M16 3l-2 3" />
      <path d="M9 13v-2" />
      <path d="M15 11v2" />
    </TablerIcon>
  )
}

export function CodeIcon(props: IconProps) {
  return (
    <TablerIcon class={props.class}>
      <path d="M7 8l-4 4l4 4" />
      <path d="M17 8l4 4l-4 4" />
      <path d="M14 4l-4 16" />
    </TablerIcon>
  )
}

export function CopyIcon(props: IconProps) {
  return (
    <TablerIcon class={props.class}>
      <path d="M7 7m0 2.667a2.667 2.667 0 0 1 2.667 -2.667h8.666a2.667 2.667 0 0 1 2.667 2.667v8.666a2.667 2.667 0 0 1 -2.667 2.667h-8.666a2.667 2.667 0 0 1 -2.667 -2.667z" />
      <path d="M4.012 16.737a2.005 2.005 0 0 1 -1.012 -1.737v-10c0 -1.1 .9 -2 2 -2h10c.75 0 1.158 .385 1.5 1" />
    </TablerIcon>
  )
}

export function CheckIcon(props: IconProps) {
  return (
    <TablerIcon class={props.class}>
      <path d="M5 12l5 5l10 -10" />
    </TablerIcon>
  )
}

export function CornerDownLeftIcon(props: IconProps) {
  return (
    <TablerIcon class={props.class}>
      <path d="M18 6v6a3 3 0 0 1 -3 3h-10l4 -4m0 8l-4 -4" />
    </TablerIcon>
  )
}

export function AdjustmentsHorizontalIcon(props: IconProps) {
  return (
    <TablerIcon class={props.class}>
      <path d="M14 6m-2 0a2 2 0 1 0 4 0a2 2 0 1 0 -4 0" />
      <path d="M4 6l8 0" />
      <path d="M16 6l4 0" />
      <path d="M8 12m-2 0a2 2 0 1 0 4 0a2 2 0 1 0 -4 0" />
      <path d="M4 12l2 0" />
      <path d="M10 12l10 0" />
      <path d="M17 18m-2 0a2 2 0 1 0 4 0a2 2 0 1 0 -4 0" />
      <path d="M4 18l11 0" />
      <path d="M19 18l1 0" />
    </TablerIcon>
  )
}

export function XIcon(props: IconProps) {
  return (
    <TablerIcon class={props.class}>
      <path d="M18 6l-12 12" />
      <path d="M6 6l12 12" />
    </TablerIcon>
  )
}

export function RefreshIcon(props: IconProps) {
  return (
    <TablerIcon class={props.class}>
      <path d="M20 11a8.1 8.1 0 0 0 -15.5 -2m-.5 -4v4h4" />
      <path d="M4 13a8.1 8.1 0 0 0 15.5 2m.5 4v-4h-4" />
    </TablerIcon>
  )
}

export function BookIcon(props: IconProps) {
  return (
    <TablerIcon class={props.class}>
      <path d="M12 6c-3-2-6-2-10-1v14c4-1 7-1 10 1 3-2 6-2 10-1V5c-4-1-7-1-10 1v14" />
    </TablerIcon>
  )
}

export function ChevronDownIcon(props: IconProps) {
  return (
    <TablerIcon class={props.class}>
      <path d="M6 9l6 6l6 -6" />
    </TablerIcon>
  )
}

export function MinusIcon(props: IconProps) {
  return (
    <TablerIcon class={props.class}>
      <path d="M5 12l14 0" />
    </TablerIcon>
  )
}

export function PlusIcon(props: IconProps) {
  return (
    <TablerIcon class={props.class}>
      <path d="M12 5l0 14" />
      <path d="M5 12l14 0" />
    </TablerIcon>
  )
}

export function PlayerPlayIcon(props: IconProps) {
  return (
    <TablerIcon class={props.class}>
      <path d="M7 4v16l13 -8z" />
    </TablerIcon>
  )
}

export function PlayerPauseIcon(props: IconProps) {
  return (
    <TablerIcon class={props.class}>
      <path d="M6 5m0 1a1 1 0 0 1 1 -1h2a1 1 0 0 1 1 1v12a1 1 0 0 1 -1 1h-2a1 1 0 0 1 -1 -1z" />
      <path d="M14 5m0 1a1 1 0 0 1 1 -1h2a1 1 0 0 1 1 1v12a1 1 0 0 1 -1 1h-2a1 1 0 0 1 -1 -1z" />
    </TablerIcon>
  )
}

export function RepeatIcon(props: IconProps) {
  return (
    <TablerIcon class={props.class}>
      <path d="M4 12v-3a3 3 0 0 1 3 -3h13m-3 -3l3 3l-3 3" />
      <path d="M20 12v3a3 3 0 0 1 -3 3h-13m3 3l-3 -3l3 -3" />
    </TablerIcon>
  )
}
