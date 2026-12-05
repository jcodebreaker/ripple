import js from '@eslint/js';
import globals from 'globals';
import figures from './lint/figures.js';

const rules = {
  eqeqeq: 'error',
  'no-var': 'error',
  'prefer-const': 'error',
  'no-implicit-globals': 'error',
  'no-unused-vars': 'error',
  'no-shadow': 'error',
  'max-lines': ['error', 300],
  'max-lines-per-function': ['error', 40],
  complexity: ['error', 12],
};

export default [
  js.configs.recommended,
  {
    files: ['web/**/*.js'],
    languageOptions: { ecmaVersion: 2024, sourceType: 'module', globals: globals.browser },
    rules,
  },
  {
    files: ['web/js/**/*.js'],
    ignores: ['web/js/format.js', 'web/js/values.js'],
    plugins: { ripple: figures },
    rules: { 'ripple/figures-through-values': 'error' },
  },
  {
    files: ['tests/web/**/*.js', 'lint/**/*.js', 'eslint.config.js'],
    languageOptions: { ecmaVersion: 2024, sourceType: 'module', globals: globals.node },
    rules,
  },
];
