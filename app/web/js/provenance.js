import { $, esc, link } from './dom.js';
import { origin } from './store.js';
import { fig, formatValue } from './values.js';
import { api } from './api.js';
import { currentToken } from './drawer.js';

const BLOCKS = '.kv>div, .dsec, .dv, .dvs, .choice, .mvl button';

const evidenceHtml = (ref) => `<div class="quote" data-q="${esc(ref.evidence_id)}">“${esc(ref.quote)}”</div>`
  + `<div class="src">${link(ref.url, ref.title)}`
  + `${ref.published_at ? ' · ' + esc(ref.published_at) : ''}</div>`
  + `<button class="ctxb" data-ctx="${esc(ref.evidence_id)}">Show the passage around it</button>`;

const driversHtml = (prov) => (prov.drivers.length
  ? `<div class="pp">Driven by ${prov.drivers.slice(0, 3).map((d) => esc(d.label)).join(', ')}</div>` : '');

const paramsHtml = (prov) => prov.params.slice(0, 2)
  .map((p) => `<div class="pp">From the model: ${esc(p.note || p.name)}</div>`).join('');

const provHtml = (vid, prov) => {
  const value = fig(vid, formatValue({ value: prov.value, unit: prov.unit }));
  const sources = prov.evidence.length ? prov.evidence.slice(0, 3).map(evidenceHtml).join('') : paramsHtml(prov);
  return `<div class="ttl"><b>${esc(prov.description)}</b>${value}</div>${driversHtml(prov)}`
    + (sources || '<div class="pp">No source document behind this figure.</div>');
};

const showContext = async (button) => {
  const id = button.dataset.ctx;
  button.disabled = true;
  try {
    const evidence = await api.evidence(id);
    const claim = evidence.claim;
    const ex = await api.excerpt(claim.doc_id, claim.span_start, claim.span_end);
    const quote = button.parentElement.querySelector(`[data-q="${CSS.escape(id)}"]`);
    if (quote) quote.innerHTML = `<span class="ctx">…${esc(ex.before)}</span><mark>${esc(ex.quote)}</mark><span class="ctx">${esc(ex.after)}…</span>`;
    button.remove();
  } catch (err) {
    button.textContent = err.message;
  }
};

const place = (target) => {
  document.querySelectorAll('#db .prov').forEach((n) => n.remove());
  const box = document.createElement('div');
  box.className = 'prov';
  box.textContent = 'Looking up where this number comes from…';
  const block = target.closest(BLOCKS) || target;
  block.after(box);
  return box;
};

const lookup = async (target) => {
  const from = origin();
  if (!from) return;
  const vids = target.dataset.vid.split(' ').filter(Boolean);
  const box = place(target);
  const token = currentToken();
  const found = await Promise.all(vids.map((vid) => api.value(from.runId, vid, from.version).catch(() => null)));
  if (token !== currentToken()) return;
  const html = found.map((prov, i) => (prov ? provHtml(vids[i], prov) : '')).join('');
  box.innerHTML = html || 'No provenance recorded for this figure.';
};

export function initProvenance() {
  $('db').addEventListener('click', (ev) => {
    const target = ev.target instanceof Element ? ev.target : null;
    if (!target) return;
    const ctxButton = target.closest('[data-ctx]');
    if (ctxButton) { ev.stopPropagation(); showContext(ctxButton); return; }
    const figure = target.closest('[data-vid]');
    if (!figure || target.closest('.prov') || figure.closest('button')) return;
    ev.stopPropagation();
    lookup(figure);
  });
}
