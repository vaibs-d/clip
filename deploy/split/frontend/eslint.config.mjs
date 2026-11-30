import js from '@eslint/js'
import globals from 'globals'
import html from 'eslint-plugin-html'

export default [
  { ignores: ['node_modules/**', 'web/samples/**'] },
  js.configs.recommended,
  {
    rules: {
      // An empty catch is how this code says "best effort, ignore failure"; any other empty block is an error.
      'no-empty': ['error', { allowEmptyCatch: true }],
      // A caught error, or a parameter named _x (kept for the call signature), may go unused;
      // every other unused name is an error.
      'no-unused-vars': ['error', { caughtErrors: 'none', argsIgnorePattern: '^_' }],
    },
  },
  {
    files: ['**/*.mjs'],
    languageOptions: { ecmaVersion: 2024, sourceType: 'module', globals: { ...globals.node } },
  },
  {
    files: ['**/*.js'],
    languageOptions: { ecmaVersion: 2024, sourceType: 'commonjs', globals: { ...globals.node } },
  },
  {
    files: ['web/**/*.js'],
    languageOptions: { ecmaVersion: 2024, sourceType: 'script', globals: { ...globals.browser } },
  },
  {
    files: ['web/**/*.html'],
    plugins: { html },
    languageOptions: { ecmaVersion: 2024, sourceType: 'script', globals: { ...globals.browser } },
  },
]
