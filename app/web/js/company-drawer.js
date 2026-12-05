import { $, esc, link, setH, setT } from './dom.js';
import { S, ctx, nodeById, origin, slotCache } from './store.js';
import { cap, colOf, pct, pctSup, share } from './format.js';
import { T, human, inTime, wallOf } from './time.js';
import { eff, fin, vidE, vidT } from './series.js';
import { clearFig, fig, missingRefs, renderTemplate, showFigHtml } from './values.js';
import { avatar } from './avatar.js';
import { makeChart } from './chart.js';
import { jump } from './playback.js';
import { api } from './api.js';
import { XBTN, currentToken, registerDrawer, select } from './drawer.js';

const LEVELS = ['', 'Low', 'Medium', 'High'];
const JUMP = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M3 8h9M8.5 4.5L12 8l-3.5 3.5"/></svg>';

const chainOf = (node) => {
  const path = [node];
  while (path[0].via_id) {
    const parent = nodeById(path[0].via_id);
    if (!parent || path.includes(parent)) break;
    path.unshift(parent);
  }
  return path;
};

const chainHtml = (node) => {
  if (node.hop === 0) return 'It starts here';
  return chainOf(node).map((p, i) => (i ? '<span class="arrow">→</span>' : '') + (p.entity_id === node.entity_id
    ? `<span>${esc(p.short_name)}</span>`
    : `<button class="chipb" data-go="${esc(p.entity_id)}">${avatar(p.entity_id, p.ticker)}${esc(p.short_name)}</button>`)).join('');
};

const whenHtml = (n) => (n.onset_hours === 0 ? 'Immediately' : wallOf(n.onset_hours) + ' ET · ' + human(n.onset_hours));

const day30 = (id) => `<span style="color:${colOf(fin(id))}">${fig(`n:${id}:e:p50:final`, pct(fin(id)))}</span>`
  + `<span style="color:var(--t4)">· ${fig(`n:${id}:e:p10:final`, pct(fin(id, 'p10')))} to ${fig(`n:${id}:e:p90:final`, pct(fin(id, 'p90')))}</span>`;

const noise = (id) => `${fig(vidT(id, 'p10'), pct(fin(id, 'tp10')))} to ${fig(vidT(id, 'p90'), pct(fin(id, 'tp90')))}`;

const meter = (level) => [1, 2, 3].map((i) => `<i class="${i <= level ? 'on' : ''}"></i>`).join('');

const driverHtml = (n, d, i) => `<div class="choice drv" data-drv="${i}"><div class="cl"><span>${esc(d.label)}</span>`
  + `${fig(`n:${n.entity_id}:d:${i}`, share(d.share))}</div><div class="ct"><i style="width:${Math.round(d.share * 100)}%"></i></div>`
  + '<div class="dq"></div></div>';

const body = (n) => {
  const id = n.entity_id;
  const drivers = n.drivers.map((d, i) => driverHtml(n, d, i)).join('');
  return `<div class="dv num" id="dV"></div><div class="dvs" id="dVs"></div>
    <div class="dchart" id="dChart"></div>
    <dl class="kv">
      <div><dt>How the shock gets here</dt><dd>${chainHtml(n)}</dd></div>
      <div><dt>When it reacts</dt><dd class="num">${whenHtml(n)}</dd></div>
      <div><dt>Expected by day 30</dt><dd class="num">${day30(id)}</dd></div>
      <div><dt>With everyday noise</dt><dd class="num">${noise(id)}</dd></div>
      <div><dt>Market value</dt><dd class="num">${n.mcap_usd ? fig(`n:${id}:mcap`, cap(n.mcap_usd)) : '—'}</dd></div>
      <div><dt>How sure we are</dt><dd><span class="meter">${meter(n.confidence_level)}</span>${LEVELS[n.confidence_level]}</dd></div>
    </dl>
    <div class="dsec"><h3>Why it moves</h3><p id="dWhy">${renderTemplate(n.why, ctx())}</p></div>
    <div class="dsec"><h3>What to watch</h3><p id="dWatch">${renderTemplate(n.watch, ctx())}</p></div>
    <div class="dsec"><h3>Where these numbers come from</h3>${drivers || '<p>No drivers recorded for this company.</p>'}</div>
    ${n.onset_hours > 0 ? `<button class="pill jump" id="dJump">${JUMP}Jump to when it reacts</button>` : ''}`;
};

const quoteHtml = (ref) => `<div class="quote">“${esc(ref.quote)}”</div>`
  + `<div class="src">${link(ref.url, ref.title)}</div>`;

const fillTemplates = async (n, token) => {
  const missing = [...missingRefs(n.why, ctx()), ...missingRefs(n.watch, ctx())];
  const from = origin();
  if (!missing.length || !from) return;
  const { runId, version } = from;
  const found = await Promise.all(missing.map((vid) => api.value(runId, vid, version).catch(() => null)));
  if (token !== currentToken()) return;
  found.forEach((res, i) => { if (res) slotCache.put(runId, version, missing[i], { value: res.value, unit: res.unit }); });
  setH($('dWhy'), renderTemplate(n.why, ctx()));
  setH($('dWatch'), renderTemplate(n.watch, ctx()));
};

const fillEvidence = async (n, token) => {
  const from = origin();
  if (!from || !n.drivers.some((d) => d.evidence_ids.length)) return;
  const prov = await api.value(from.runId, `n:${n.entity_id}:e:p50:final`, from.version).catch(() => null);
  if (!prov || token !== currentToken()) return;
  const refs = new Map(prov.evidence.map((e) => [e.evidence_id, e]));
  n.drivers.forEach((d, i) => {
    const box = document.querySelector(`#db [data-drv="${i}"] .dq`);
    const html = d.evidence_ids.map((eid) => refs.get(eid)).filter(Boolean).slice(0, 2).map(quoteHtml).join('');
    if (box) box.innerHTML = html;
  });
};

const liveFigure = (n) => {
  const t = T(S.u);
  const dv = $('dV');
  if (t < n.onset_hours) {
    clearFig(dv, '—');
    dv.style.color = 'var(--t3)';
    setT($('dVs'), 'Not reached yet · the shock arrives in ' + inTime(n.onset_hours - t));
    return;
  }
  showFigHtml(dv, vidE(n.entity_id, 'p50', t), pctSup(eff(n.entity_id, 'p50', t)));
  dv.style.color = 'var(--t1)';
  setT($('dVs'), human(t) + ' · ' + wallOf(t) + ' ET');
};

function renderCompany(s) {
  const n = nodeById(s.id);
  if (!n) return null;
  $('dh').innerHTML = `${avatar(n.entity_id, n.ticker)}<div class="tt"><b>${esc(n.name)}</b><small>${esc(n.role)} · ${esc(n.ticker)}</small></div>${XBTN}`;
  const db = $('db');
  db.innerHTML = body(n);
  db.querySelectorAll('[data-go]').forEach((b) => b.addEventListener('click', () => select({ type: 'co', id: b.dataset.go })));
  const jumpBtn = $('dJump');
  if (jumpBtn) jumpBtn.addEventListener('click', () => jump(n.onset_hours + 1));
  const chart = makeChart($('dChart'), () => n.entity_id, { h: 130, xlabels: true });
  chart.build();
  const token = currentToken();
  fillTemplates(n, token);
  fillEvidence(n, token);
  return { chart, update: () => { chart.update(S.u); liveFigure(n); } };
}

registerDrawer('co', renderCompany);
