import { BrandBilibiliIcon, BrandGithubIcon, BrandXIcon } from '../icons'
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

export function StatusBar() {
  return (
    <footer class="border-edge bg-surface text-fg-muted flex h-9 shrink-0 items-center justify-between gap-3 border-t px-3 text-xs sm:px-4">
      <span class="min-w-0 truncate">&copy; 2026&ndash;2027 Xiangdong Zeng</span>
      <div class="flex shrink-0 items-center gap-1">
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
