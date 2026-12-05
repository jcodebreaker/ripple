import { $ } from './dom.js';
import { S, onRunSwitch } from './store.js';

export const XBTN = '<button class="ibtn" id="dx" aria-label="Close"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M4 4l8 8M12 4l-8 8"/></svg></button>';

const hooks = [];
const renderers = {};
let view = null;
let token = 0;

export const onSelect = (fn) => { hooks.push(fn); };

export const registerDrawer = (type, fn) => { renderers[type] = fn; };

export const currentToken = () => token;

const close = () => {
  const drawer = $('drawer');
  document.body.classList.remove('dopen');
  drawer.classList.remove('open');
  drawer.setAttribute('aria-hidden', 'true');
  view = null;
};

const open = () => {
  const drawer = $('drawer');
  document.body.classList.add('dopen');
  drawer.classList.add('open');
  drawer.setAttribute('aria-hidden', 'false');
  $('dx').addEventListener('click', () => select(null));
};

export function select(s, keepScroll = false) {
  token += 1;
  const fn = s && renderers[s.type];
  const body = $('db');
  const scroll = body.scrollTop;
  view = fn ? fn(s) : null;
  S.sel = view ? s : null;
  hooks.forEach((hook) => hook());
  if (!view) { close(); return; }
  open();
  body.scrollTop = keepScroll ? scroll : 0;
}

onRunSwitch(() => select(null));

export function refreshDrawer() {
  if (S.sel) select(S.sel, true);
}

export function updateDrawer() {
  if (view && view.update) view.update();
}

export function rebuildDrawerChart() {
  if (view && view.chart) view.chart.build();
}
