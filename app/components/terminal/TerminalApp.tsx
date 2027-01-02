import { createEffect, createMemo, createSignal, onSettled, untrack } from 'solid-js'
import {
  DEFAULT_AXES,
  DEFAULT_FEATURES,
  cloneAxes,
  cloneFeatures,
  type AxesState,
  type AxisTag,
  type ControlGroupId,
  type FeatureKey,
  type FeaturesState,
} from '../../data/controls'
import { type QuickExample } from '../../data/examples'
import { type VideoSpeed } from '../../data/videos'
import { GUIDE_CHAPTERS, getChapterById, getNextChapterId } from '../../guide/chapters'
import { createGuideRunner } from '../../guide/runner'
import {
  createDefaultSnapshot,
  createSessionManager,
  readCompletedChapters,
  readIntroSeen,
  writeCompletedChapters,
  writeIntroSeen,
} from '../../guide/sessions'
import {
  INITIAL_GUIDE_STATE,
  createBrowserClock,
  type GuidePanel,
  type GuideRunState,
  type SessionSnapshot,
} from '../../guide/types'
import { createFontLoader } from '../../stores/createFontLoader'
import {
  clampAxisValue,
  countCompletedCommands,
  formatFontVariationSettings,
  formatStatusSummary,
  hasByeCommand,
  resetAllControls,
  resetControlGroup,
  restoreReplayDefaults,
} from '../../terminal/controls'
import { INITIAL_INPUT, hasNonAscii, type SelectionRange } from '../../terminal/edit'
import { resolveLayout, type DebugView } from '../../terminal/layout'
import { createVideoPlaybackController, detectVideoSpec } from '../../terminal/video'
import { FontControls } from './FontControls'
import { GuideBar, GuidePrompt } from './GuideBar'
import { SourceBar, type SourceBarHandle } from './SourceBar'
import { BarPanel, StatusBar, type Panel } from './StatusBar'
import { TerminalSurface, type TerminalSurfaceHandle } from './TerminalSurface'

export function TerminalApp() {
  const fontLoader = createFontLoader()

  const [text, setText] = createSignal(INITIAL_INPUT)
  const [selection, setSelection] = createSignal<SelectionRange>({
    start: INITIAL_INPUT.length,
    end: INITIAL_INPUT.length,
  })
  const [axes, setAxes] = createSignal<AxesState>(cloneAxes(DEFAULT_AXES))
  const [features, setFeatures] = createSignal<FeaturesState>(cloneFeatures(DEFAULT_FEATURES))

  const [panel, setPanel] = createSignal<Panel | null>(null)
  const [controlGroup, setControlGroup] = createSignal<ControlGroupId>('playback')
  const [videoPlaying, setVideoPlaying] = createSignal(false)
  const [videoSpeed, setVideoSpeed] = createSignal<VideoSpeed>(1)
  const [videoLoop, setVideoLoop] = createSignal(false)
  const [sourceFocused, setSourceFocused] = createSignal(false)

  const [viewportWidth, setViewportWidth] = createSignal<number | null>(null)
  const [reducedMotion, setReducedMotion] = createSignal(false)
  const [introDisplay, setIntroDisplay] = createSignal<string | null>(null)
  const [guideState, setGuideState] = createSignal<GuideRunState>({ ...INITIAL_GUIDE_STATE })
  const [completedIds, setCompletedIds] = createSignal<string[]>([])
  const [canRestoreDraft, setCanRestoreDraft] = createSignal(false)
  const [userInteractedDuringLoad, setUserInteractedDuringLoad] = createSignal(false)

  let terminalHandle: TerminalSurfaceHandle | undefined
  let sourceHandle: SourceBarHandle | undefined
  let initialReadyHandled = false

  const sessionManager = createSessionManager(INITIAL_INPUT)

  const currentSnapshot = (): SessionSnapshot => ({
    text: text(),
    selection: selection(),
    axes: cloneAxes(axes()),
    features: cloneFeatures(features()),
  })

  const applySessionSnapshot = (snapshot: SessionSnapshot) => {
    setText(snapshot.text)
    setSelection(snapshot.selection)
    setAxes(cloneAxes(snapshot.axes))
    setFeatures(cloneFeatures(snapshot.features))
    terminalHandle?.syncFromExternal(
      snapshot.text,
      snapshot.selection.start,
      snapshot.selection.end,
    )
    sourceHandle?.syncFromExternal(snapshot.text, snapshot.selection.start, snapshot.selection.end)
  }

  const setTextProgrammatic = (nextText: string) => {
    const end = nextText.length
    setText(nextText)
    setSelection({ start: end, end })
    terminalHandle?.syncFromExternal(nextText, end, end)
    sourceHandle?.syncFromExternal(nextText, end, end)
  }

  const closePanel = () => {
    setPanel(null)
    terminalHandle?.focus()
  }

  const openSource = () => {
    setPanel('source')
    guideRunner.handleUserEvent({ kind: 'action', action: 'openSource' })
  }

  const openGuidePanel = (tool: GuidePanel) => {
    if (tool === 'source') {
      openSource()
    } else if (tool === null) {
      closePanel()
    } else {
      setControlGroup(tool)
      setPanel('controls')
    }
  }

  const togglePanel = (next: Panel) => {
    if (panel() === next) return closePanel()
    if (guideState().mode === 'intro') skipIntro()
    else if (guideState().running) guideRunner.pause()
    if (next === 'source') openSource()
    else setPanel(next)
  }

  const applyAxisChange = (axis: AxisTag, rawValue: number, notifyGuide: boolean) => {
    const value = clampAxisValue(axis, rawValue)
    setAxes((prev) => ({ ...prev, [axis]: value }))
    if (notifyGuide) {
      guideRunner.handleUserEvent({ kind: 'axis', axis, value })
    }
  }

  const applyFeatureChange = (
    feature: FeatureKey,
    value: boolean | string,
    notifyGuide = false,
  ) => {
    const resolved = layout()
    const resolvedManual = (fallback: FeaturesState['manual']) =>
      resolved
        ? {
            topGraphics: resolved.topGraphics,
            compactRows: resolved.compactRows,
            wideCols: resolved.wideCols,
          }
        : fallback
    setFeatures((prev) => {
      switch (feature) {
        case 'calt':
        case 'cv01':
          return typeof value === 'boolean' ? { ...prev, [feature]: value } : prev
        case 'debugView':
          return { ...prev, debugView: (value === '' ? null : value) as DebugView }
        case 'layoutMode': {
          if (value !== 'auto' && value !== 'manual') return prev
          if (value === 'manual' && prev.layoutMode === 'auto') {
            return { ...prev, layoutMode: 'manual', manual: resolvedManual(prev.manual) }
          }
          return { ...prev, layoutMode: value }
        }
        case 'topGraphics':
        case 'compactRows':
        case 'wideCols': {
          if (typeof value !== 'boolean') return prev
          const baseManual = prev.layoutMode === 'auto' ? resolvedManual(prev.manual) : prev.manual
          return {
            ...prev,
            layoutMode: 'manual',
            manual: { ...baseManual, [feature]: value },
          }
        }
      }
    })
    if (notifyGuide) {
      guideRunner.handleUserEvent({ kind: 'feature', feature, value })
    }
  }

  const markChapterComplete = (chapterId: string) => {
    setCompletedIds((prev) => {
      if (prev.includes(chapterId)) return prev
      const next = [...prev, chapterId]
      writeCompletedChapters(next, window.localStorage)
      return next
    })
  }

  const enterChapter = (chapterId: string, saveCurrent = true) => {
    if (saveCurrent && guideState().chapterId === chapterId) return closePanel()
    const chapter = getChapterById(chapterId)
    if (!chapter) return
    videoController.pause()
    const result = sessionManager.enterChapter(chapterId, saveCurrent ? currentSnapshot() : null)
    setPanel(null)
    applySessionSnapshot(result.snapshot)
    setCanRestoreDraft(sessionManager.hasReplayBackup(chapterId))
    if (result.isFresh) {
      void guideRunner.startChapter(chapter, 0)
    } else {
      guideRunner.restoreChapterWait(
        chapter,
        result.progress.stepIndex,
        result.progress.waitSatisfied,
      )
    }
    terminalHandle?.focus()
  }

  const guideRunner = createGuideRunner({
    clock: createBrowserClock(),
    getReducedMotion: () => reducedMotion(),
    // The runner may write and read multiple commands before Solid commits the frame.
    getText: () => terminalHandle!.getText(),
    getAxes: () => axes(),
    callbacks: {
      onStateChange: (next) => {
        setGuideState({ ...next })
        if (next.mode === 'chapter' && next.chapterId) {
          sessionManager.setChapterProgress(next.chapterId, next)
        }
      },
      onIntroDisplay: (value) => setIntroDisplay(value),
      onSetText: setTextProgrammatic,
      onOpenPanel: openGuidePanel,
      onSetAxis: (axis, value) => applyAxisChange(axis, value, false),
      onSetFeature: applyFeatureChange,
      onIntroComplete: () => {
        writeIntroSeen(true, window.localStorage)
        enterChapter(GUIDE_CHAPTERS[0].id, false)
      },
      onChapterComplete: markChapterComplete,
    },
  })

  const exitGuide = () => {
    videoController.pause()
    guideRunner.stop()
    setCanRestoreDraft(false)
    setPanel(null)
    applySessionSnapshot(sessionManager.enterPersonal(currentSnapshot()))
    terminalHandle?.focus()
  }

  const replayChapter = () => {
    const chapterId = guideState().chapterId
    const chapter = chapterId ? getChapterById(chapterId) : undefined
    if (!chapterId || !chapter) return
    videoController.pause()
    const fresh = sessionManager.replayChapter(chapterId, currentSnapshot())
    setCanRestoreDraft(true)
    setPanel(null)
    applySessionSnapshot(fresh)
    void guideRunner.startChapter(chapter, 0)
    terminalHandle?.focus()
  }

  const restoreDraft = () => {
    const chapterId = guideState().chapterId
    if (chapterId && sessionManager.restoreReplayBackup(chapterId)) enterChapter(chapterId, false)
  }

  const replayIntro = () => {
    videoController.pause()
    sessionManager.saveActive(currentSnapshot())
    guideRunner.stop()
    setCanRestoreDraft(false)
    closePanel()
    applySessionSnapshot(createDefaultSnapshot(INITIAL_INPUT))
    void guideRunner.runIntro()
  }

  const skipIntro = () => {
    guideRunner.stop()
    writeIntroSeen(true, window.localStorage)
    applySessionSnapshot(sessionManager.restorePersonal())
    terminalHandle?.focus()
  }

  const handleGuideNext = () => {
    const state = guideState()
    const chapter = state.chapterId ? getChapterById(state.chapterId) : undefined
    const nextStep = chapter?.steps[state.stepIndex + 1]
    const keepControlsOpen =
      panel() === 'controls' &&
      (nextStep?.kind === 'awaitAxis' ||
        nextStep?.kind === 'awaitFeature' ||
        nextStep?.kind === 'awaitAction' ||
        nextStep?.kind === 'setAxis' ||
        nextStep?.kind === 'setFeature' ||
        nextStep?.kind === 'suggest')
    if (!keepControlsOpen && nextStep?.kind !== 'openPanel') closePanel()
    if (guideRunner.advance() !== 'chapterEnd') return
    const currentId = guideState().chapterId
    const nextId = currentId ? getNextChapterId(currentId) : null
    if (nextId) {
      enterChapter(nextId)
    } else {
      exitGuide()
    }
  }

  const handleLoadGuideSnippet = (command: string, options?: { resetCursor?: boolean }) => {
    videoController.pause()
    if (options?.resetCursor) {
      setAxes((prev) => ({ ...prev, CURX: DEFAULT_AXES.CURX, CURY: DEFAULT_AXES.CURY }))
    }
    setTextProgrammatic(command)
    sessionManager.saveActive(currentSnapshot())
  }

  const handleSelectExample = (example: QuickExample) => {
    videoController.pause()
    const reset = resetAllControls()
    const nextAxes = example.axes ? { ...reset.axes, ...example.axes } : reset.axes
    setAxes(nextAxes)
    setFeatures(reset.features)
    setTextProgrammatic(example.command)
    sessionManager.saveActive(currentSnapshot())
    if (example.openGroup) {
      setControlGroup(example.openGroup)
      setPanel('controls')
    } else {
      closePanel()
    }
  }

  const claimPersonalOnInput = () => {
    if (fontLoader.status() !== 'ready') {
      setUserInteractedDuringLoad(true)
      writeIntroSeen(true, window.localStorage)
    }
    if (guideState().mode === 'intro') {
      writeIntroSeen(true, window.localStorage)
      sessionManager.activatePersonal()
    }
  }

  const handleCompositionStart = () => {
    claimPersonalOnInput()
    guideRunner.pause()
  }

  const commitUserChange = (
    origin: 'terminal' | 'source',
    nextText: string,
    nextSelection: SelectionRange,
  ) => {
    const prevText = text()
    setText(nextText)
    setSelection(nextSelection)
    if (origin === 'terminal') {
      sourceHandle?.syncFromExternal(nextText, nextSelection.start, nextSelection.end)
    } else {
      terminalHandle?.syncFromExternal(nextText, nextSelection.start, nextSelection.end)
    }
    claimPersonalOnInput()
    const executed = countCompletedCommands(nextText) > countCompletedCommands(prevText)
    guideRunner.handleUserEvent({ kind: executed ? 'execute' : 'edit', text: nextText })
  }

  const handleSourceSelection = (nextSelection: SelectionRange) => {
    setSelection(nextSelection)
    terminalHandle?.syncSelection(nextSelection.start, nextSelection.end)
  }

  const handleSetCursor = (rawX: number, rawY: number) => {
    const nextX = clampAxisValue('CURX', rawX)
    const nextY = clampAxisValue('CURY', rawY)
    const prev = axes()
    if (prev.CURX === nextX && prev.CURY === nextY) return
    setAxes({ ...prev, CURX: nextX, CURY: nextY })
    if (prev.CURX !== nextX) {
      guideRunner.handleUserEvent({ kind: 'axis', axis: 'CURX', value: nextX })
    }
    if (prev.CURY !== nextY) {
      guideRunner.handleUserEvent({ kind: 'axis', axis: 'CURY', value: nextY })
    }
  }

  const handleScrubTime = (value: number) => {
    videoController.pause()
    applyAxisChange('TIME', value, true)
  }

  const handleToggleVideoPlay = () => {
    if (videoController.isPlaying()) {
      videoController.pause()
      guideRunner.handleUserEvent({ kind: 'action', action: 'videoPause' })
    } else {
      videoController.play()
      guideRunner.handleUserEvent({ kind: 'action', action: 'videoPlay' })
    }
  }

  const handleRestoreReplayDefaults = () => {
    setAxes((prev) => restoreReplayDefaults(prev))
    guideRunner.handleUserEvent({ kind: 'axis', axis: 'HIST', value: DEFAULT_AXES.HIST })
    guideRunner.handleUserEvent({ kind: 'axis', axis: 'STEP', value: DEFAULT_AXES.STEP })
  }

  const handleResetGroup = (group: ControlGroupId) => {
    if (group === 'video') videoController.pause()
    const reset = resetControlGroup(group, axes(), features())
    setAxes(reset.axes)
    setFeatures(reset.features)
    if (group === 'playback') {
      guideRunner.handleUserEvent({ kind: 'axis', axis: 'HIST', value: reset.axes.HIST })
    } else if (group === 'debugger') {
      guideRunner.handleUserEvent({ kind: 'axis', axis: 'STEP', value: reset.axes.STEP })
    }
  }

  const handleResetAllControls = () => {
    videoController.pause()
    const reset = resetAllControls()
    setAxes(reset.axes)
    setFeatures(reset.features)
    guideRunner.handleUserEvent({ kind: 'axis', axis: 'HIST', value: reset.axes.HIST })
    guideRunner.handleUserEvent({ kind: 'axis', axis: 'STEP', value: reset.axes.STEP })
  }

  const videoSpec = createMemo(() => detectVideoSpec(text()))
  const videoController = createVideoPlaybackController({
    getTime: () => axes().TIME,
    getDurationSec: () => videoSpec().durationSec,
    getSpeed: () => videoSpeed(),
    getLoop: () => videoLoop(),
    onCommitTime: (value) => applyAxisChange('TIME', value, false),
    onPlayingChange: setVideoPlaying,
  })

  const layout = createMemo(() => {
    const width = viewportWidth()
    if (width === null) return undefined
    const f = features()
    return resolveLayout({
      viewportWidth: width,
      mode: f.layoutMode,
      manual: f.manual,
      calt: f.calt,
      cv01: f.cv01,
      debugView: f.debugView,
    })
  })

  const fontVariationSettings = createMemo(() => formatFontVariationSettings(axes()))
  const nonAscii = createMemo(() => hasNonAscii(text()))
  const byePresent = createMemo(() => hasByeCommand(text()))
  const commandCount = createMemo(() => countCompletedCommands(text()))
  const summaryItems = createMemo(() =>
    formatStatusSummary({ axes: axes(), features: features(), layout: layout() }),
  )

  const showLoadingOverlay = createMemo(
    () => fontLoader.status() !== 'ready' && !userInteractedDuringLoad(),
  )

  createEffect(
    () => fontLoader.status(),
    (status) => {
      if (status !== 'ready' || initialReadyHandled) return
      initialReadyHandled = true
      untrack(() => {
        if (userInteractedDuringLoad() || panel() || guideState().mode !== 'idle') return
        if (readIntroSeen(window.localStorage)) {
          terminalHandle?.focus()
        } else {
          writeIntroSeen(true, window.localStorage)
          void guideRunner.runIntro()
        }
      })
    },
  )

  onSettled(() => {
    const controller = new AbortController()
    const { signal } = controller
    const media = window.matchMedia('(prefers-reduced-motion: reduce)')

    setViewportWidth(window.innerWidth)
    setReducedMotion(media.matches)
    setCompletedIds(readCompletedChapters(window.localStorage))

    window.addEventListener('resize', () => setViewportWidth(window.innerWidth), { signal })
    media.addEventListener('change', () => setReducedMotion(media.matches), { signal })
    document.addEventListener(
      'visibilitychange',
      () => {
        if (!document.hidden) return
        videoController.pause()
        if (guideState().mode === 'intro') skipIntro()
        else guideRunner.pause()
      },
      { signal },
    )
    document.addEventListener(
      'keydown',
      (event) => {
        if (event.key !== 'Escape' || event.isComposing || event.defaultPrevented) return
        if (panel()) {
          event.preventDefault()
          closePanel()
        } else if (guideState().mode === 'intro') {
          event.preventDefault()
          skipIntro()
        } else if (guideState().running) {
          event.preventDefault()
          guideRunner.pause()
        }
      },
      { signal },
    )

    return () => {
      videoController.dispose()
      guideRunner.stop()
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
      <main
        class="bg-surface flex min-h-0 flex-1 overflow-auto px-4 pt-4 pb-14 sm:px-6 sm:pt-6"
        onMouseDown={handleStageMouseDown}
      >
        <TerminalSurface
          text={text()}
          selection={selection()}
          externalFocused={sourceFocused()}
          layout={layout()}
          fontVariationSettings={fontVariationSettings()}
          displayOverride={introDisplay()}
          fontStatus={fontLoader.status()}
          showLoadingOverlay={showLoadingOverlay()}
          onRetryFont={fontLoader.retry}
          onOpenSource={openSource}
          onCompositionStart={handleCompositionStart}
          onChange={(nextText, nextSel) => commitUserChange('terminal', nextText, nextSel)}
          onSelectionChange={setSelection}
          onReady={(handle) => (terminalHandle = handle)}
        />
      </main>
      <StatusBar
        panel={panel()}
        hasNonAscii={nonAscii()}
        summaryItems={summaryItems()}
        fontStatus={fontLoader.status()}
        onRetryFont={fontLoader.retry}
        onToggle={togglePanel}
        onSubmit={() => terminalHandle?.submitSemicolon()}
        prompt={
          <GuidePrompt
            state={guideState()}
            text={text()}
            onLoadSnippet={handleLoadGuideSnippet}
            onNext={handleGuideNext}
            onSkipIntro={skipIntro}
            onPause={guideRunner.pause}
          />
        }
      >
        <BarPanel id="guide" active={panel()} label="Guide chapters">
          <GuideBar
            activeChapterId={guideState().chapterId}
            completedIds={completedIds()}
            canRestoreDraft={canRestoreDraft()}
            onSelectChapter={enterChapter}
            onSelectExample={handleSelectExample}
            onReplayIntro={replayIntro}
            onReplayChapter={replayChapter}
            onRestoreDraft={restoreDraft}
            onExit={exitGuide}
          />
        </BarPanel>
        <BarPanel id="controls" active={panel()} label="Font controls">
          <FontControls
            activeGroup={controlGroup()}
            axes={axes()}
            features={features()}
            layout={layout()}
            hasBye={byePresent()}
            commandCount={commandCount()}
            videoSpec={videoSpec()}
            videoPlaying={videoPlaying()}
            videoSpeed={videoSpeed()}
            videoLoop={videoLoop()}
            onSelectGroup={setControlGroup}
            onSetAxis={(axis, value) => applyAxisChange(axis, value, true)}
            onSetCursor={handleSetCursor}
            onSetFeature={(feature, value) => applyFeatureChange(feature, value, true)}
            onScrubTime={handleScrubTime}
            onToggleVideoPlay={handleToggleVideoPlay}
            onCycleVideoSpeed={() => setVideoSpeed((speed) => (speed === 1 ? 2 : 1))}
            onToggleVideoLoop={() => setVideoLoop((loop) => !loop)}
            onRestoreReplayDefaults={handleRestoreReplayDefaults}
            onResetGroup={handleResetGroup}
            onResetAll={handleResetAllControls}
          />
        </BarPanel>
        <BarPanel id="source" active={panel()} label="Source editor">
          <SourceBar
            open={panel() === 'source'}
            text={text()}
            selection={selection()}
            onCompositionStart={handleCompositionStart}
            onClose={closePanel}
            onChange={(nextText, nextSel) => commitUserChange('source', nextText, nextSel)}
            onSelectionChange={handleSourceSelection}
            onFocusChange={setSourceFocused}
            onReady={(handle) => (sourceHandle = handle)}
          />
        </BarPanel>
      </StatusBar>
    </div>
  )
}
