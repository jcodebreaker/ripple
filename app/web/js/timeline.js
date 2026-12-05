import { $, esc, h } from './dom.js';
import { S, ctx, nodeById } from './store.js';
import { T, rel, wallOf } from './time.js';
import { renderTemplate } from './values.js';
import { avatar } from './avatar.js';
import { jump } from './playback.js';
import { select } from './drawer.js';
import { playerById } from './players.js';

export const KIND = {
  SHOCK: ['Shock', 'var(--warn)'],
  MARKET: ['Market', 'var(--acc)'],
  AGENT: ['Player', 'var(--violet)'],
  SIGNAL: ['Signal', 'var(--teal)'],
};
const HEAD = '<div class="tr th"><span>When</span><span>What happens</span><span>Kind</span><span>Who it touches</span></div>';
let rows = [];

export const events = () => (S.snapshot ? S.snapshot.timeline : []);

const whoHtml = (e) => {
  const node = e.entity_id && nodeById(e.entity_id);
  if (node) return `${avatar(node.entity_id, node.ticker)}<span>${esc(node.short_name)}</span>`;
  const player = e.player_id && playerById(e.player_id);
  if (player) return `<span class="av" style="background:var(--fill2);color:var(--t2)">AI</span><span>${esc(player.player.name)}</span>`;
  return '';
};

const open = (e) => {
  jump(e.t_hours + 0.4);
  if (e.entity_id && nodeById(e.entity_id)) select({ type: 'co', id: e.entity_id });
  else if (e.player_id && playerById(e.player_id)) select({ type: 'pl', id: e.player_id });
};

export function buildTimeline() {
  const host = $('tbl');
  const list = events();
  host.innerHTML = HEAD;
  rows = list.map((e) => {
    const kind = KIND[e.kind] || KIND.SIGNAL;
    const b = h(`<button class="tr"><span class="tm"><span class="num">${wallOf(e.t_hours)}</span>`
      + `<small class="num">${e.t_hours === 0 ? 'Start' : rel(e.t_hours)}</small></span>`
      + `<span class="ev">${renderTemplate(e.text, ctx())}</span>`
      + `<span class="kd"><i style="background:${kind[1]}"></i>${kind[0]}</span><span class="af">${whoHtml(e)}</span></button>`);
    b.addEventListener('click', () => open(e));
    host.appendChild(b);
    return { e, b, cls: '' };
  });
  if (!rows.length) host.insertAdjacentHTML('beforeend', '<div class="tr"><span></span><span class="ev">Events appear once the first picture arrives.</span></div>');
}

export function updateTimeline() {
  const t = T(S.u);
  let cur = -1;
  rows.forEach((r, i) => { if (t >= r.e.t_hours) cur = i; });
  rows.forEach((r, i) => {
    const cls = 'tr' + (i > cur ? ' fut' : i === cur ? ' cur' : '');
    if (r.cls !== cls) { r.b.className = cls; r.cls = cls; }
  });
}
