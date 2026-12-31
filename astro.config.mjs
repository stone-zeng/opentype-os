// @ts-check
import tailwindcss from '@tailwindcss/vite'
import { defineConfig } from 'astro/config'

export default defineConfig({
  srcDir: './app',
  vite: {
    plugins: [/** @type {any} */ (tailwindcss())],
  },
})
