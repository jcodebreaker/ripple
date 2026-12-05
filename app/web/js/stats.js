import { $, esc, resetH, setH, setT } from './dom.js';
import { S, ctx, hubNode, others } from './store.js';
import { band, bandSup, colOf, pct, pctSup, usd } from './format.js';
import { T, inTime } from './time.js';
import { chapterAt, eff, fin, halfWidth, isProxy, reached, vidE } from './series.js';
import { clearFig, fig, renderTemplate, showFigHtml } from './values.js';

const marketMoved = (t) => {
  let total = 0;
  const vids = [];
  S.snapshot.nodes.forEach((n) => {
    if (!reached(n, t) || !n.mcap_usd) return;
    total += (n.mcap_usd * eff(n.entity_id, 'p50', t)) / 100;
    vids.push(vidE(n.entity_id, 'p50', t), `n:${n.entity_id}:mcap`);
  });
  return { total, vids };
};

const biggest = (t) => {
  let best = null;
  let bestV = 0;
  others().forEach((n) => {
    if (!reached(n, t)) return;
    const v = eff(n.entity_id, 'p50', t);
    if (!best || Math.abs(v) > Math.abs(bestV)) { best = n; bestV = v; }
  });
  return { best, bestV };
};

const updateStats = (t) => {
  const all = others();
  const moved = marketMoved(t);
  if (moved.vids.length) showFigHtml($('sVal'), moved.vids.join(' '), usd(moved.total));
  else clearFig($('sVal'), '—');
  setT($('sValS'), 'Across all ' + S.snapshot.nodes.length + ' companies');
  const reachedCount = all.filter((n) => reached(n, t)).length;
  setT($('sReach'), reachedCount + ' of ' + all.length);
  const next = all.filter((n) => n.onset_hours > t).sort((a, b) => a.onset_hours - b.onset_hours)[0];
  setT($('sReachS'), next ? 'Next: ' + next.short_name + ' in ' + inTime(next.onset_hours - t) : 'Every company has moved');
  const { best, bestV } = biggest(t);
  if (best) {
    setH($('sBig'), `${esc(best.short_name)} <span style="color:${colOf(bestV)}">${fig(vidE(best.entity_id, 'p50', t), pct(bestV))}</span>`);
    setT($('sBigS'), best.role);
  } else {
    setT($('sBig'), '—');
    setT($('sBigS'), 'Waiting for the first ring');
  }
};

const updateRange = (hub) => {
  const w = halfWidth(hub);
  const proxy = isProxy(hub);
  setT($('sRangeL'), proxy ? 'Usual monthly range' : 'Options market expects');
  setH($('sRange'), fig(`n:${hub.entity_id}:b:final`, bandSup(w)));
  setT($('sRangeS'), proxy ? hub.short_name + ' · volatility proxy, not options data' : hub.short_name + ' move priced in this month');
  setT($('rangeLegend'), proxy ? 'Usual range (proxy)' : 'Options range');
};

const updateHero = (hub, t) => {
  const id = hub.entity_id;
  const v = eff(id, 'p50', t);
  setH($('hV'), fig(vidE(id, 'p50', t), pctSup(v)));
  const capHtml = hub.mcap_usd ? fig(`${vidE(id, 'p50', t)} n:${id}:mcap`, usd((hub.mcap_usd * v) / 100)) : '—';
  setH($('hCap'), '≈ ' + capHtml + ' in market value');
  const final = fin(id);
  const w = halfWidth(hub);
  const ref = isProxy(hub) ? 'the usual range' : 'the options market';
  const mid = `<b>${fig(`n:${id}:e:p50:final`, pct(final))}</b>`;
  const range = `<b>${fig(`n:${id}:b:final`, band(w))}</b>`;
  setH($('insight'), Math.abs(final) > w + 0.3
    ? `By day 30 the middle run is ${mid}, a bigger move than ${ref} (${range}).`
    : `By day 30 the middle run is ${mid}, inside ${ref} (${range}).`);
  const ch = chapterAt(t);
  if (ch) { setT($('nowTag'), ch.tag); setH($('nowTxt'), renderTemplate(ch.text, ctx())); }
};

const DEFAULT_IDS = ['sVal', 'sValS', 'sReach', 'sReachS', 'sBigL', 'sBig', 'sBigS', 'sRangeL', 'sRange', 'sRangeS',
  'heroTitle', 'rangeLegend', 'hV', 'hVs', 'insight', 'nowTag', 'nowTxt'];
let defaults = [];

export function captureDefaults() {
  defaults = DEFAULT_IDS.map((id) => [id, $(id).innerHTML]);
}

const restoreDefaults = () => {
  defaults.forEach(([id, html]) => {
    const node = $(id);
    resetH(node, html);
    delete node.dataset.vid;
  });
};

export function renderStats() {
  const hub = hubNode();
  if (!hub) { restoreDefaults(); return; }
  const t = T(S.u);
  setT($('heroTitle'), hub.short_name + ' share price, simulated');
  setT($('sBigL'), 'Biggest mover after ' + hub.short_name);
  setT($('hVs').firstChild, 'since ' + S.snapshot.meta.clock_label);
  updateStats(t);
  updateRange(hub);
  updateHero(hub, t);
}
