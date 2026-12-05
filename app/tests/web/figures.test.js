import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { Linter } from 'eslint';
import plugin, { FIGURE, hasFigure } from '../../lint/figures.js';
import { BYPASSES } from './bypasses.js';

const WEB = new URL('../../web/', import.meta.url);
const EXEMPT = new Set(['format.js', 'values.js']);
const config = [{
  files: ['**/*.js'],
  languageOptions: { ecmaVersion: 2024, sourceType: 'module' },
  plugins: { ripple: plugin },
  rules: { 'ripple/figures-through-values': 'error' },
}];

const lint = (code) => new Linter({ configType: 'flat' }).verify(code, config, 'x.js');

const problems = () => readdirSync(new URL('js/', WEB))
  .filter((name) => name.endsWith('.js') && !EXEMPT.has(name))
  .flatMap((name) => lint(readFileSync(new URL(`js/${name}`, WEB), 'utf8')).map((m) => `${name}:${m.line} ${m.message}`));

test('every figure in the app is rendered through values.js', () => {
  assert.deepEqual(problems(), []);
});

test('the page ships no hand-written figures', () => {
  const html = readFileSync(new URL('index.html', WEB), 'utf8').replace(/<(?!span class="sup")[^>]+>/g, ' ');
  assert.equal(hasFigure(html), false, html.match(FIGURE)?.[0]);
});

test('every known bypass is caught', () => {
  for (const [name, code] of Object.entries(BYPASSES)) {
    const found = lint(code);
    assert.ok(found.every((m) => !m.fatal), `${name} does not parse`);
    assert.ok(found.some((m) => m.ruleId === 'ripple/figures-through-values'), name);
  }
});

test('the check catches untagged figures', () => {
  const caught = [
    "setH(dv, '0<span class=\"sup\">.00</span>%');",
    'setT(node, pct(v, 2));',
    'node.innerHTML = `${usd(x)} moved`;',
    "label('$0');",
    'label(`${n} is 12%`);',
  ];
  caught.forEach((code) => assert.ok(lint(code).length > 0, code));
});

test('the check allows tagged figures, placeholders and style values', () => {
  const allowed = [
    'setH(dv, fig(vid, pctSup(v)));',
    'showFig(node, vid, pct(v, 2));',
    'showFigHtml(node, vid, usd(x));',
    'showFigHtml(node, `n:${id}:mcap`, usd(x));',
    "setH(dv, '—');",
    "bar.style.left = 50 - w + '%';",
    "bar.style.left = '50%';",
    "label('x', { top: y * 100 + '%' });",
    'const fill = `<i style="width:${w}%"></i>`;',
    'label(`${n} runs`);',
    'const fill = `hsl(${hue} 45% 82%)`;',
    "style.transform = 'translateX(-100%)';",
    "const colour = '#5FC99B';",
    "setT(node, Math.round(dt * 60) + 'm');",
    "import { pct as p } from './format.js'; setH(node, fig(vid, p(v)));",
    "import * as F from './format.js'; setH(node, fig(vid, F.pct(v)));",
    'const share = 0.5; move(a, ox * share);',
  ];
  allowed.forEach((code) => assert.deepEqual(lint(code), [], code));
});
