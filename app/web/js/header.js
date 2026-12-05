import { $, esc, h, setH, setT } from './dom.js';
import { S } from './store.js';
import { count } from './format.js';

let onAssume = () => {};

export const setAssumeHandler = (fn) => { onAssume = fn; };

const metaLine = (snapshot) => {
  const sep = '<i>·</i>';
  const chip = snapshot.preliminary ? '<span class="ws">Preliminary</span>' : '';
  return `${count(snapshot.n_runs)} simulated runs${sep}Next ${snapshot.meta.horizon_days} days${sep}`
    + `Built from ${count(snapshot.meta.n_sources)} sources${chip}`;
};

const waiting = () => {
  if (!S.run) return 'Type a question above, or pick one from Recent what-ifs';
  if (S.run.status === 'error') return 'This question could not be answered';
  return S.shock ? 'Building the first picture…' : 'Reading the question…';
};

export function renderHeader() {
  const snapshot = S.snapshot;
  const title = snapshot ? snapshot.meta.title : S.shock ? S.shock.title : S.run ? S.run.question : 'Ask a what-if to start';
  const category = snapshot ? snapshot.meta.category : S.shock ? S.shock.category : 'New what-if';
  setT($('title'), title);
  setT($('crumbCat'), category);
  document.title = 'Ripple · ' + title;
  setH($('metaLine'), snapshot ? metaLine(snapshot) : esc(waiting()));
}

const segment = (assumption) => {
  const buttons = assumption.options.map((o) => `<button data-k="${esc(assumption.key)}" data-v="${esc(o.value)}"`
    + `${o.value === assumption.value ? ' class="on"' : ''}>${esc(o.label)}</button>`).join('');
  const node = h(`<div class="seg"><span class="lbl">${esc(assumption.label)}</span>${buttons}</div>`);
  node.querySelectorAll('button').forEach((b) => b.addEventListener('click', () => {
    if (b.classList.contains('on')) return;
    node.querySelectorAll('button').forEach((x) => x.classList.toggle('on', x === b));
    onAssume(b.dataset.k, b.dataset.v);
  }));
  return node;
};

export function renderAssumptions() {
  const box = $('actions');
  box.querySelectorAll('.seg').forEach((n) => n.remove());
  const note = box.querySelector('.note');
  const list = S.shock ? S.shock.assumptions : [];
  list.forEach((a) => box.insertBefore(segment(a), note));
  note.hidden = !list.length;
}

export const assumptionValues = () => Object.fromEntries((S.shock ? S.shock.assumptions : []).map((a) => [a.key, a.value]));

export const optionLabels = (shock) => shock.assumptions.map((a) => {
  const found = a.options.find((o) => o.value === a.value);
  return found ? found.label : a.value;
});
