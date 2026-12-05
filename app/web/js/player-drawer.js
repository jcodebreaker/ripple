import { $, esc, setH, setT } from './dom.js';
import { S, ctx, hubNode } from './store.js';
import { count, pct, share } from './format.js';
import { T, human, wallOf } from './time.js';
import { fig, renderTemplate } from './values.js';
import { jump } from './playback.js';
import { XBTN, registerDrawer } from './drawer.js';
import { iconOf, playerById, playerState } from './players.js';

const NOTE = 'AI players pick actions and explain them. They never set prices: the numbers come from past events and the links between companies.';

const scenarioLine = (actionId) => {
  const hub = hubNode();
  const sc = S.snapshot.scenarios.find((x) => x.action_id === actionId);
  if (!hub || !sc) return '';
  return `<div class="src">${esc(sc.label)} · ${esc(hub.short_name)}: ${fig(`sc:${sc.scenario_id}:hub`, pct(sc.hub_p50_final))}</div>`;
};

const choices = (result) => {
  const pid = result.player.player_id;
  return [...result.histogram].sort((a, b) => b.share - a.share).map((x, i) => `<div class="choice ${i === 0 ? 'best' : ''}">`
    + `<div class="cl"><span>${esc(x.label)}</span>${fig(`p:${pid}:${x.action_id}`, share(x.share))}</div>`
    + `<div class="ct"><i style="width:${Math.round(x.share * 100)}%"></i></div>${scenarioLine(x.action_id)}</div>`).join('');
};

const moves = (result) => result.moves.map((m, i) => `<button data-t="${m.t_hours}"><span class="dot" data-i="${i}"></span>`
  + `<span class="tm num">${wallOf(m.t_hours)}</span><span>${renderTemplate(m.text, ctx())}</span></button>`).join('');

const live = (result) => {
  const t = T(S.u);
  const st = playerState(result, t);
  setH($('aNow'), st.html);
  const first = result.moves[0];
  setT($('aNowS'), st.cls === 'wait' ? (first ? 'First move at ' + wallOf(first.t_hours) + ' ET' : 'No moves in this run') : st.label + ' · ' + human(t));
  document.querySelectorAll('#db .mvl .dot').forEach((d) => d.classList.toggle('on', t >= result.moves[Number(d.dataset.i)].t_hours));
};

function renderPlayer(s) {
  const result = playerById(s.id);
  if (!result) return null;
  const p = result.player;
  $('dh').innerHTML = `<span class="av" style="background:var(--fill2);color:var(--t1)">${iconOf(p.player_id)}</span>`
    + `<div class="tt"><b>${esc(p.name)}</b><small>${esc(p.who)}</small></div>${XBTN}`;
  const db = $('db');
  db.innerHTML = `
    <div class="dsec first"><h3>Right now</h3><p id="aNow" class="anow"></p><p id="aNowS" class="anows"></p></div>
    <div class="dsec"><h3>What it sees</h3><p>${esc(p.sees)}</p></div>
    <div class="dsec"><h3>What it chose across ${count(S.snapshot.n_runs)} runs</h3>${choices(result)}</div>
    <div class="dsec"><h3>Its moves in this run</h3><div class="mvl">${moves(result)}</div></div>
    <div class="dsec"><p class="closing">${NOTE}</p></div>`;
  db.querySelectorAll('.mvl button').forEach((b) => b.addEventListener('click', () => jump(Number(b.dataset.t) + 0.3)));
  return { update: () => live(result) };
}

registerDrawer('pl', renderPlayer);
