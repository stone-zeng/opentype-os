import { createSignal, onSettled, type Accessor } from 'solid-js'
import {
  createFontLoaderController,
  type FontLoadStatus,
  type FontLoaderController,
} from '../terminal/fontLoader'

export interface FontLoaderStore {
  status: Accessor<FontLoadStatus>
  retry: () => void
}

export function createFontLoader(): FontLoaderStore {
  const [status, setStatus] = createSignal<FontLoadStatus>('loading')
  let controller: FontLoaderController | undefined

  onSettled(() => {
    if (typeof document === 'undefined' || !('fonts' in document)) {
      setStatus('ready')
      return
    }
    controller = createFontLoaderController({
      fonts: document.fonts,
      onStatus: setStatus,
    })
    controller.start()
    return () => {
      controller?.dispose()
      controller = undefined
    }
  })

  return {
    status,
    retry: () => controller?.retry(),
  }
}
