import { $ } from './dom.js';
import { S } from './store.js';
import { HORIZON, T } from './time.js';
import { jump, toggle } from './playback.js';
import { select } from './drawer.js';
import { events } from './timeline.js';

const step = (forward) => {
  const t = T(S.u);
  const list = events();
  const next = forward
    ? list.find((e) => e.t_hours > t + 0.45)
    : [...list].reverse().find((e) => e.t_hours + 0.4 < t - 0.05);
  jump(next ? next.t_hours + 0.4 : forward ? HORIZON : 0);
};

const inField = (ev, target) => {
  if (!target || !target.closest('input,textarea')) return false;
  if (ev.key === 'Escape') target.blur();
  return true;
};

const onKey = (ev) => {
  const target = ev.target instanceof Element ? ev.target : null;
  if ((ev.metaKey || ev.ctrlKey) && ev.key.toLowerCase() === 'k') { ev.preventDefault(); $('ask').focus(); return; }
  if (inField(ev, target)) return;
  if (ev.key === ' ') {
    if (target && target.closest('button,[role="button"]')) return;
    ev.preventDefault();
    toggle();
  } else if (ev.key === 'Escape') select(null);
  else if (ev.key === 'ArrowRight' || ev.key === 'ArrowLeft') { ev.preventDefault(); step(ev.key === 'ArrowRight'); }
};

export function initKeyboard() {
  document.addEventListener('keydown', onKey);
}
