import { $, esc, h, setH, setT } from './dom.js';
import { S, ctx } from './store.js';
import { T } from './time.js';
import { renderTemplate } from './values.js';
import { select } from './drawer.js';

const ICONS = [
  'M3 13.5h10M4.5 13.5V7M8 13.5V7M11.5 13.5V7M2.5 7L8 3l5.5 4z',
  'M4.5 12h7.5a2.5 2.5 0 00.3-5A3.5 3.5 0 005.5 6a3 3 0 00-1 6z',
  'M5 3.5h6v9H5zM3 6h2M3 10h2M11 6h2M11 10h2',
  'M2.5 13.5V8l3 2V8l3 2V8l3 2V4h2v9.5z',
  'M2.5 12.5l3.5-4 3 2.5 4.5-6',
];
const CHEV = '<svg class="chev" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M6 3.5L10.5 8 6 12.5"/></svg>';
let rows = [];

export const iconOf = (playerId) => {
  const list = S.snapshot ? S.snapshot.players : [];
  const i = Math.max(0, list.findIndex((r) => r.player.player_id === playerId));
  return `<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"><path d="${ICONS[i % ICONS.length]}"/></svg>`;
};

export const playerById = (id) => (S.snapshot ? S.snapshot.players.find((r) => r.player.player_id === id) : null);

export function playerState(result, t) {
  let i = -1;
  result.moves.forEach((m, j) => { if (t >= m.t_hours) i = j; });
  if (i < 0) return { cls: 'wait', label: 'Waiting', html: 'Not involved yet' };
  const decided = t >= result.player.decision_t_hours;
  return { cls: decided ? 'done' : 'act', label: decided ? 'Decided' : 'Acting', html: renderTemplate(result.moves[i].text, ctx()) };
}

export function buildPlayers() {
  const host = $('agents');
  host.innerHTML = '';
  const list = S.snapshot ? S.snapshot.players : [];
  rows = list.map((r) => {
    const id = r.player.player_id;
    const b = h(`<button class="row"><span class="ic">${iconOf(id)}</span><span class="rn"><b>${esc(r.player.name)}</b>`
      + `<small class="now-doing"></small></span><span class="st"></span>${CHEV}</button>`);
    b.addEventListener('click', () => select({ type: 'pl', id }));
    host.appendChild(b);
    return { r, b, doing: b.querySelector('.now-doing'), st: b.querySelector('.st') };
  });
  if (!rows.length) host.innerHTML = '<div class="empty">Players appear once the first picture arrives.</div>';
  markPlayers();
}

export function markPlayers() {
  rows.forEach((x) => x.b.classList.toggle('sel', !!S.sel && S.sel.type === 'pl' && S.sel.id === x.r.player.player_id));
}

export function updatePlayers() {
  if (!rows.length) return;
  const t = T(S.u);
  rows.forEach((x) => {
    const st = playerState(x.r, t);
    x.st.className = 'st ' + st.cls;
    setT(x.st, st.label);
    setH(x.doing, st.html);
  });
}
