import { $, el, esc } from './dom.js';
import { S } from './store.js';
import { colOf, pct, tenths } from './format.js';
import { T, inTime } from './time.js';
import { eff, fin, reached, vidE } from './series.js';
import { layoutNetwork, pickNodes, CENTER, RINGS } from './layout.js';
import { svgBadge } from './avatar.js';
import { select } from './drawer.js';
import { clearFig, fig, showFig } from './values.js';

const SOLID_CONFIDENCE = 0.75;
let svg = null;
let nodes = [];
let edges = [];
let hoverN = null;

const scaffold = (host) => {
  if (svg) svg.remove();
  svg = el('svg', { viewBox: '30 58 860 462', role: 'img', 'aria-label': 'Network of companies affected by the shock' });
  host.insertBefore(svg, $('ntip'));
  el('circle', { cx: CENTER.x, cy: CENTER.y, r: 190, fill: 'none', stroke: 'rgba(255,255,255,.06)', 'stroke-dasharray': '2 6' }, svg);
  el('ellipse', { cx: CENTER.x, cy: CENTER.y, rx: RINGS[2].rx, ry: RINGS[2].ry + 20, fill: 'none', stroke: 'rgba(255,255,255,.04)', 'stroke-dasharray': '2 6' }, svg);
  const rt1 = el('text', { x: 450, y: 84, 'text-anchor': 'middle', fill: '#6E6E7B', 'font-size': 14 }, svg);
  rt1.textContent = 'First ring · within hours';
  const rt2 = el('text', { x: 40, y: 512, fill: '#6E6E7B', 'font-size': 14 }, svg);
  rt2.textContent = 'Second ring · days';
  return { gE: el('g', {}, svg), gP: el('g', {}, svg), gN: el('g', {}, svg) };
};

const exposureSlot = (via, id) => {
  const prefix = `edge:${via}>${id}:`;
  for (const [key, item] of S.slots) if (key.startsWith(prefix) && key.endsWith(':exposure')) return item;
  return null;
};

const edgeInferred = (via, id) => {
  const prefix = `${via}>${id}:`;
  for (const [key, edge] of S.edges) if (key.startsWith(prefix)) return edge.inferred;
  return false;
};

const buildEdge = (layer, n, pos) => {
  const p = pos.get(n.via_id);
  const c = pos.get(n.entity_id);
  const dx = c.x - p.x;
  const dy = c.y - p.y;
  const cx = (p.x + c.x) / 2 - dy * 0.1;
  const cy = (p.y + c.y) / 2 + dx * 0.1;
  const path = el('path', { class: 'edge', d: `M${p.x} ${p.y} Q${tenths(cx)} ${tenths(cy)} ${c.x} ${c.y}`, fill: 'none', 'stroke-width': 1, 'stroke-linecap': 'round' }, layer.gE);
  const glow = el('circle', { r: 7, fill: 'rgba(169,180,255,.22)', opacity: 0 }, layer.gP);
  const dot = el('circle', { r: 2.8, fill: '#C9CFFF', opacity: 0 }, layer.gP);
  return { n, parent: nodes.find((x) => x.n.entity_id === n.via_id).n, path, glow, dot, len: path.getTotalLength() };
};

const buildNode = (layer, n, at) => {
  const g = el('g', { class: 'node', tabindex: 0, role: 'button', 'aria-label': n.name + ', ' + n.role }, layer.gN);
  el('circle', { cx: at.x, cy: at.y, r: at.r + 5, class: 'selr' }, g);
  const base = el('circle', { cx: at.x, cy: at.y, r: at.r, class: 'base' }, g);
  const fill = el('circle', { cx: at.x, cy: at.y, r: at.r, fill: fin(n.entity_id) < 0 ? DN : UP, opacity: 0 }, g);
  const rb = Math.max(11, at.r - Math.max(4, at.r * 0.28));
  const badge = svgBadge(g, n.entity_id, n.ticker, at.x, at.y, rb);
  const tk = el('text', { x: at.x, y: at.y + at.r + 19, class: 'tk' }, g);
  tk.textContent = n.short_name.toUpperCase();
  const val = el('text', { x: at.x, y: at.y + at.r + 37, class: 'mv' }, g);
  const open = () => select({ type: 'co', id: n.entity_id });
  g.addEventListener('click', open);
  g.addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); ev.stopPropagation(); open(); }
  });
  g.addEventListener('pointerenter', () => { hoverN = n; });
  g.addEventListener('pointerleave', () => { hoverN = null; $('ntip').style.opacity = 0; });
  return { n, g, base, fill, val, badge };
};

export function buildNetwork() {
  const host = $('net');
  if (!S.snapshot) { if (svg) svg.remove(); svg = null; nodes = []; edges = []; return; }
  const shown = pickNodes(S.snapshot.nodes, 12);
  const pos = layoutNetwork(shown);
  const layer = scaffold(host);
  nodes = shown.map((n) => buildNode(layer, n, pos.get(n.entity_id)));
  edges = shown.filter((n) => n.via_id && pos.has(n.via_id)).map((n) => buildEdge(layer, n, pos));
  markNetwork();
}

export function markNetwork() {
  nodes.forEach((x) => x.g.classList.toggle('sel', !!S.sel && S.sel.type === 'co' && S.sel.id === x.n.entity_id));
}

const DN = '#F0876A';
const UP = '#5FC99B';
const QUIET = '#E5C07B';
const WAIT = '#6E6E7B';

const labelColour = (on, v) => {
  if (!on) return WAIT;
  if (Math.abs(v) < 0.05) return QUIET;
  return v < 0 ? DN : UP;
};

const showLabel = (x, on, v, t) => {
  const n = x.n;
  if (!on) clearFig(x.val, 'in ' + inTime(n.onset_hours - t));
  else if (Math.abs(v) < 0.05) showFig(x.val, vidE(n.entity_id, 'p50', t), 'Reacting…');
  else showFig(x.val, vidE(n.entity_id, 'p50', t), pct(v));
};

const updateNode = (x, t, maxB) => {
  const n = x.n;
  const on = reached(n, t);
  const v = on ? eff(n.entity_id, 'p50', t) : 0;
  const k = Math.min(1, Math.abs(v) / (n.hop === 0 ? 12 : maxB));
  const falling = on ? v < 0 : fin(n.entity_id) < 0;
  x.fill.setAttribute('fill', falling ? DN : UP);
  x.fill.setAttribute('opacity', on ? 0.18 + 0.72 * k : 0);
  x.base.setAttribute('stroke-dasharray', on ? '' : '3 3');
  x.badge.setAttribute('opacity', on ? 1 : 0.42);
  x.val.setAttribute('fill', labelColour(on, v));
  showLabel(x, on, v, t);
};

const edgeStyle = (e, on) => {
  const slot = exposureSlot(e.parent.entity_id, e.n.entity_id);
  const confidence = slot ? slot.confidence : e.n.confidence;
  const firm = confidence >= SOLID_CONFIDENCE && !edgeInferred(e.parent.entity_id, e.n.entity_id);
  e.path.classList.toggle('pulse', !!slot && slot.status === 'researching');
  if (!on) return { stroke: 'rgba(255,255,255,.09)', dash: '2 4' };
  const stroke = fin(e.n.entity_id) < 0 ? 'rgba(240,135,106,.45)' : 'rgba(95,201,155,.5)';
  return { stroke, dash: firm ? '' : '5 4' };
};

const updateEdge = (e, t) => {
  const pa = e.parent.onset_hours;
  const ca = e.n.onset_hours;
  const style = edgeStyle(e, t >= ca);
  e.path.setAttribute('stroke', style.stroke);
  e.path.setAttribute('stroke-dasharray', style.dash);
  const travelling = t >= pa && t < ca;
  if (!travelling) { e.dot.setAttribute('opacity', 0); e.glow.setAttribute('opacity', 0); return; }
  const pt = e.path.getPointAtLength(((t - pa) / Math.max(0.3, ca - pa)) * e.len);
  [e.dot, e.glow].forEach((d) => { d.setAttribute('cx', pt.x); d.setAttribute('cy', pt.y); d.setAttribute('opacity', 1); });
};

export function updateNetwork() {
  if (!nodes.length) return;
  const t = T(S.u);
  const maxB = Math.max(0.01, ...nodes.filter((x) => x.n.hop > 0).map((x) => Math.abs(fin(x.n.entity_id))));
  nodes.forEach((x) => updateNode(x, t, maxB));
  edges.forEach((e) => updateEdge(e, t));
}

export function initNetwork() {
  const host = $('net');
  const tip = $('ntip');
  host.addEventListener('pointermove', (ev) => {
    if (!hoverN) return;
    const r = host.getBoundingClientRect();
    const n = hoverN;
    const t = T(S.u);
    const v = eff(n.entity_id, 'p50', t);
    const state = reached(n, t)
      ? `<span style="color:${colOf(v)}">${fig(vidE(n.entity_id, 'p50', t), pct(v, 2))}</span> now`
      : 'Reached in ' + inTime(n.onset_hours - t);
    tip.innerHTML = `<b>${esc(n.name)}</b> · ${esc(n.role)}<br>${state}`;
    let x = ev.clientX - r.left + 14;
    if (x > r.width - 200) x -= 210;
    tip.style.left = x + 'px';
    tip.style.top = ev.clientY - r.top + 12 + 'px';
    tip.style.opacity = 1;
  });
}
