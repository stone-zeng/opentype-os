import { createMemo, createSignal, onSettled, Show } from 'solid-js'
import { INITIAL_INPUT, hasNonAscii, type SelectionRange } from '../../terminal/edit'
import { DEFAULT_MANUAL_LAYOUT, resolveLayout } from '../../terminal/layout'
import { SourceBar, type SourceBarHandle } from './SourceBar'
import { StatusBar } from './StatusBar'
import { TerminalSurface, type TerminalSurfaceHandle } from './TerminalSurface'

export function TerminalApp() {
  const [text, setText] = createSignal(INITIAL_INPUT)
  const [selection, setSelection] = createSignal<SelectionRange>({
    start: INITIAL_INPUT.length,
    end: INITIAL_INPUT.length,
  })
  const [sourceMounted, setSourceMounted] = createSignal(false)
  const [sourceOpen, setSourceOpen] = createSignal(false)
  const [sourceFocused, setSourceFocused] = createSignal(false)
  const [viewportWidth, setViewportWidth] = createSignal<number | null>(null)

  let terminalHandle: TerminalSurfaceHandle | undefined
  let sourceHandle: SourceBarHandle | undefined
  let openFrame1: number | undefined
  let openFrame2: number | undefined

  const layout = createMemo(() => {
    const width = viewportWidth()
    if (width === null) return undefined
    return resolveLayout({
      viewportWidth: width,
      mode: 'auto',
      manual: DEFAULT_MANUAL_LAYOUT,
      calt: true,
      cv01: false,
      debugView: null,
    })
  })

  const nonAscii = createMemo(() => hasNonAscii(text()))

  const handleTerminalChange = (nextText: string, nextSelection: SelectionRange) => {
    setText(nextText)
    setSelection(nextSelection)
    sourceHandle?.syncFromExternal(nextText, nextSelection.start, nextSelection.end)
  }

  const handleSourceChange = (nextText: string, nextSelection: SelectionRange) => {
    setText(nextText)
    setSelection(nextSelection)
    terminalHandle?.syncFromExternal(nextText, nextSelection.start, nextSelection.end)
  }

  const handleSourceSelection = (nextSelection: SelectionRange) => {
    setSelection(nextSelection)
    terminalHandle?.syncSelection(nextSelection.start, nextSelection.end)
  }

  const cancelPendingOpen = () => {
    if (openFrame1 !== undefined) cancelAnimationFrame(openFrame1)
    if (openFrame2 !== undefined) cancelAnimationFrame(openFrame2)
    openFrame1 = undefined
    openFrame2 = undefined
  }

  const closeSource = () => {
    cancelPendingOpen()
    if (!sourceOpen()) return
    const currentText = text()
    const currentSelection = selection()
    setSourceOpen(false)
    setSourceFocused(false)
    terminalHandle?.syncFromExternal(currentText, currentSelection.start, currentSelection.end)
    terminalHandle?.focus()
  }

  const toggleSource = () => {
    if (sourceOpen()) {
      closeSource()
      return
    }
    if (!sourceMounted()) {
      setSourceMounted(true)
      cancelPendingOpen()
      openFrame1 = requestAnimationFrame(() => {
        openFrame2 = requestAnimationFrame(() => {
          openFrame1 = undefined
          openFrame2 = undefined
          setSourceOpen(true)
        })
      })
      return
    }
    setSourceOpen(true)
  }

  onSettled(() => {
    const controller = new AbortController()
    const { signal } = controller

    setViewportWidth(window.innerWidth)
    window.addEventListener('resize', () => setViewportWidth(window.innerWidth), { signal })
    document.addEventListener(
      'keydown',
      (event) => {
        if (event.key === 'Escape' && sourceOpen() && !event.isComposing) {
          event.preventDefault()
          closeSource()
        }
      },
      { signal },
    )

    return () => {
      cancelPendingOpen()
      controller.abort()
    }
  })

  const handleStageMouseDown = (event: MouseEvent) => {
    if (event.button !== 0) return
    const target = event.currentTarget
    if (event.target !== target || !(target instanceof HTMLElement)) return
    if (event.offsetX >= target.clientWidth || event.offsetY >= target.clientHeight) return
    event.preventDefault()
    terminalHandle?.focus()
  }

  return (
    <div class="flex h-dvh w-full flex-col">
      <div class="relative flex min-h-0 flex-1">
        <main
          class="bg-surface flex min-h-0 flex-1 overflow-auto p-4 sm:p-6"
          onMouseDown={handleStageMouseDown}
        >
          <TerminalSurface
            text={text()}
            selection={selection()}
            externalFocused={sourceFocused()}
            layout={layout()}
            onChange={handleTerminalChange}
            onSelectionChange={setSelection}
            onReady={(handle) => (terminalHandle = handle)}
          />
        </main>
        <Show when={sourceMounted()}>
          <SourceBar
            open={sourceOpen()}
            text={text()}
            selection={selection()}
            hasNonAscii={nonAscii()}
            onChange={handleSourceChange}
            onSelectionChange={handleSourceSelection}
            onFocusChange={setSourceFocused}
            onReady={(handle) => (sourceHandle = handle)}
          />
        </Show>
      </div>
      <StatusBar
        hasNonAscii={nonAscii()}
        sourceOpen={sourceOpen()}
        onToggleSource={toggleSource}
        onSubmit={() => terminalHandle?.submitSemicolon()}
      />
    </div>
  )
}
