import tailwindcss from '@tailwindcss/vite'
import { defineConfig } from 'vite-plus'

export default defineConfig({
  fmt: {
    ignorePatterns: ['assets/**', 'pyproject.toml'],
    overrides: [
      {
        files: ['**/*.md'],
        options: { tabWidth: 4 },
      },
    ],
    printWidth: 100,
    semi: false,
    singleQuote: true,
    sortImports: { newlinesBetween: false },
    sortTailwindcss: true,
  },
  lint: {
    ignorePatterns: ['assets/**', 'pyproject.toml'],
    rules: {
      'vite-plus/prefer-vite-plus-imports': 'error',
      'vite-plus/vitest-matcher-types': 'error',
    },
    jsPlugins: [{ name: 'vite-plus', specifier: 'vite-plus/oxlint-plugin' }],
    options: { typeAware: true, typeCheck: true },
  },
  plugins: [tailwindcss()],
  test: { include: ['app/**/*.test.ts'] },
})
