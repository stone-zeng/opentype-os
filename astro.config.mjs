// @ts-check
import solidJs from '@astrojs/solid-js'
import tailwindcss from '@tailwindcss/vite'
import { defineConfig } from 'astro/config'

export default defineConfig({
  srcDir: './app',
  integrations: [solidJs()],
  vite: {
    plugins: [/** @type {any} */ (tailwindcss())],
  },
})
