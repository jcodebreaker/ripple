import { $, esc, h, setH } from './dom.js';
import { showFig } from './values.js';
import { S, others } from './store.js';
import { colOf, pct } from './format.js';
import { T, inTime } from './time.js';
import { eff, fin, reached, vidE } from './series.js';
import { avatar } from './avatar.js';
import { select } from './drawer.js';

const SHOWN = 8;
const CLOCK = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5"><circle cx="8" cy="8" r="6"/><path d="M8 5v3.2l2 1.3"/></svg>';
let rows = [];

const rankMark = (n) => {
  if (n.rank_prev === null || n.rank_prev === undefined || n.rank_prev === n.rank) return '';
  const up = n.rank < n.rank_prev;
  return `<span class="rk ${up ? 'up' : 'dn'}" title="${up ? 'Moved up' : 'Moved down'} since the last picture">${up ? '▲' : '▼'}</span>`;
};

const row = (n) => {
  const b = h(`<button class="row" data-id="${esc(n.entity_id)}">${avatar(n.entity_id, n.ticker)}`
    + `<span class="rn"><b>${esc(n.name)}</b><small>${esc(n.role)}</small></span>${rankMark(n)}`
    + '<span class="bar"><i></i></span><span class="rv num"></span></button>');
  b.addEventListener('click', () => select({ type: 'co', id: n.entity_id }));
  return { n, b, v: b.querySelector('.rv'), bar: b.querySelector('.bar i') };
};

export function layoutList() {
  const total = rows.length;
  rows.forEach((r, i) => { r.b.style.display = S.all || i < SHOWN ? '' : 'none'; });
  const more = $('more');
  more.hidden = total <= SHOWN;
  $('moreTxt').textContent = S.all ? 'Show fewer' : 'Show all ' + total + ' companies';
  more.querySelector('.pl').textContent = S.all ? '−' : '+' + Math.max(0, total - SHOWN);
}

export function buildList() {
  const host = $('list');
  host.innerHTML = '';
  rows = others().map(row);
  rows.forEach((r) => host.appendChild(r.b));
  if (!rows.length) host.innerHTML = '<div class="empty">Companies appear here once the first picture arrives.</div>';
  layoutList();
  markSelection();
}

export function markSelection() {
  rows.forEach((r) => r.b.classList.toggle('sel', !!S.sel && S.sel.type === 'co' && S.sel.id === r.n.entity_id));
}

const liveCell = (node, n, t) => {
  if (!reached(n, t)) {
    node.className = 'rv wait num';
    setH(node, CLOCK + 'in ' + inTime(n.onset_hours - t));
    node.style.color = '';
    delete node.dataset.vid;
    return;
  }
  const v = eff(n.entity_id, 'p50', t);
  node.className = 'rv num';
  if (Math.abs(v) < 0.05) { showFig(node, vidE(n.entity_id, 'p50', t), 'Reacting…'); node.style.color = 'var(--warn)'; return; }
  showFig(node, vidE(n.entity_id, 'p50', t), pct(v, 2));
  node.style.color = colOf(v);
};

export function updateList() {
  if (!rows.length) return;
  const t = T(S.u);
  const maxB = Math.max(0.01, ...rows.map((r) => Math.abs(fin(r.n.entity_id))));
  rows.forEach((r) => {
    liveCell(r.v, r.n, t);
    const v = reached(r.n, t) ? eff(r.n.entity_id, 'p50', t) : 0;
    const w = Math.min(50, (Math.abs(v) / maxB) * 50);
    r.bar.style.background = colOf(v);
    r.bar.style.width = w + '%';
    r.bar.style.left = v < 0 ? 50 - w + '%' : '50%';
  });
}

export function initList() {
  $('more').addEventListener('click', () => { S.all = !S.all; layoutList(); });
}
