import { el, h } from './dom.js';
import { pct, tenths, tick } from './format.js';
import { T, U, human } from './time.js';
import { chapterAt, eff, vidE } from './series.js';
import { fig } from './values.js';
import { pause, seek } from './playback.js';

const W = 1000;
const TOP = 8;
const BOT = 6;
const N = 140;
const X_LABELS = [[0, 'Now'], [6, '6h'], [24, 'Day 1'], [72, 'Day 3'], [168, 'Week 1'], [336, 'Week 2'], [720, 'Day 30']];
let uid = 0;

const scaffold = (host, H) => {
  host.innerHTML = '';
  const svg = el('svg', { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: 'none' }, host);
  const id = 'c' + (uid += 1);
  const defs = el('defs', {}, svg);
  const lg = el('linearGradient', { id: id + 'g', x1: 0, y1: 0, x2: 0, y2: 1 }, defs);
  el('stop', { offset: '0', 'stop-color': '#A9B4FF', 'stop-opacity': 0.30 }, lg);
  el('stop', { offset: '1', 'stop-color': '#A9B4FF', 'stop-opacity': 0.10 }, lg);
  const clip = el('clipPath', { id: id + 'p' }, defs);
  const parts = {
    svg,
    clipR: el('rect', { x: 0, y: -50, width: 0, height: H + 100 }, clip),
    gGrid: el('g', {}, svg),
    bandF: el('path', { fill: 'rgba(169,180,255,.06)' }, svg),
    bandP: el('path', { fill: `url(#${id}g)`, 'clip-path': `url(#${id}p)` }, svg),
    lineF: el('path', { fill: 'none', stroke: 'rgba(211,216,255,.35)', 'stroke-width': 1.5, 'stroke-dasharray': '3 4', 'vector-effect': 'non-scaling-stroke' }, svg),
    lineP: el('path', { fill: 'none', stroke: '#D3D8FF', 'stroke-width': 2, 'stroke-linejoin': 'round', 'vector-effect': 'non-scaling-stroke', 'clip-path': `url(#${id}p)` }, svg),
    hv: h('<div class="hv"></div>'),
    ph: h('<div class="ph"></div>'),
    dot: h('<div class="pdot"></div>'),
    tip: h('<div class="tipc"></div>'),
  };
  host.append(parts.hv, parts.ph, parts.dot, parts.tip);
  return parts;
};

const sample = (id) => {
  const vs = [];
  for (let i = 0; i <= N; i++) {
    const t = T(i / N);
    vs.push([eff(id, 'p50', t), eff(id, 'p10', t), eff(id, 'p90', t)]);
  }
  return vs;
};

const bounds = (vs, implied) => {
  let lo = 0;
  let hi = 0.5;
  vs.forEach(([, a, b]) => { lo = Math.min(lo, a); hi = Math.max(hi, b); });
  if (implied) { lo = Math.min(lo, -implied); hi = Math.max(hi, implied); }
  const pad = (hi - lo) * 0.08;
  return [lo - pad, hi + pad];
};

class Chart {
  constructor(host, getId, opt) {
    this.host = host;
    this.getId = getId;
    this.opt = opt;
    this.H = opt.h;
    this.p = scaffold(host, this.H);
    this.labels = [];
    this.ymin = 0;
    this.ymax = 1;
    this.drag = false;
    this.listen();
  }

  y(v) { return TOP + ((this.ymax - v) / (this.ymax - this.ymin)) * (this.H - TOP - BOT); }

  P(i, v) { return tenths((i / N) * W) + ' ' + tenths(this.y(v)); }

  label(html, cls, style) {
    const l = h(`<div class="${cls}">${html}</div>`);
    Object.assign(l.style, style);
    this.host.appendChild(l);
    this.labels.push(l);
  }

  clear() {
    this.p.gGrid.innerHTML = '';
    this.labels.forEach((l) => l.remove());
    this.labels.length = 0;
  }

  line(v, stroke, dash) {
    el('line', { x1: 0, x2: W, y1: this.y(v), y2: this.y(v), stroke, 'vector-effect': 'non-scaling-stroke', 'stroke-dasharray': dash }, this.p.gGrid);
  }

  grid(implied) {
    this.clear();
    const step = this.ymax - this.ymin > 24 ? 10 : 5;
    for (let g = Math.ceil(this.ymin / step) * step; g <= this.ymax; g += step) {
      this.line(g, g === 0 ? 'rgba(255,255,255,.16)' : 'rgba(255,255,255,.05)', g === 0 ? '' : '2 4');
      this.label(tick(g), 'yl num', { top: (this.y(g) / this.H) * 100 + '%' });
    }
    if (implied) {
      [implied, -implied].forEach((v) => {
        this.line(v, 'rgba(229,192,123,.5)', '5 5');
        this.label(this.opt.impliedLabel() + ' ' + fig(this.opt.impliedVid(), pct(v, 1)), 'yl impl num', { top: (this.y(v) / this.H) * 100 + '%', right: '44px' });
      });
    }
    if (!this.opt.xlabels) return;
    X_LABELS.forEach(([t, s]) => {
      const style = { left: U(t) * 100 + '%' };
      if (t === 0) style.transform = 'none';
      if (t === 720) style.transform = 'translateX(-100%)';
      this.label(s, 'xl', style);
    });
  }

  build() {
    const id = this.getId();
    const p = this.p;
    if (!id) { [p.bandF, p.bandP, p.lineF, p.lineP].forEach((path) => path.setAttribute('d', '')); this.clear(); return; }
    const implied = this.opt.implied ? this.opt.implied() : 0;
    const vs = sample(id);
    [this.ymin, this.ymax] = bounds(vs, implied);
    let ln = '';
    let up = '';
    let dn = '';
    vs.forEach(([v, , b], i) => { ln += (i ? 'L' : 'M') + this.P(i, v); up += (i ? 'L' : 'M') + this.P(i, b); });
    for (let i = N; i >= 0; i--) dn += 'L' + this.P(i, vs[i][1]);
    [p.bandF, p.bandP].forEach((path) => path.setAttribute('d', up + dn + 'Z'));
    [p.lineF, p.lineP].forEach((path) => path.setAttribute('d', ln));
    this.grid(implied);
  }

  update(u) {
    const id = this.getId();
    const p = this.p;
    p.dot.style.opacity = id ? '' : 0;
    p.ph.style.opacity = id ? '' : 0;
    if (!id) return;
    p.clipR.setAttribute('width', u * W);
    p.ph.style.left = u * 100 + '%';
    p.dot.style.left = u * 100 + '%';
    p.dot.style.top = (this.y(eff(id, 'p50', T(u))) / this.H) * 100 + '%';
  }

  uAt(ev) {
    const r = this.host.getBoundingClientRect();
    return Math.max(0, Math.min(1, (ev.clientX - r.left) / r.width));
  }

  hover(ev) {
    const id = this.getId();
    if (!id) return;
    const uu = this.uAt(ev);
    const t = T(uu);
    const r = this.host.getBoundingClientRect();
    const ch = chapterAt(t);
    const p = this.p;
    p.hv.style.left = uu * 100 + '%';
    p.hv.style.opacity = 1;
    p.tip.innerHTML = `<b>${human(t)}</b>${ch ? ' · ' + ch.tag : ''}<br>Middle run ${fig(vidE(id, 'p50', t), pct(eff(id, 'p50', t)))}`
      + `<br>8 in 10 runs ${fig(vidE(id, 'p10', t), pct(eff(id, 'p10', t)))} to ${fig(vidE(id, 'p90', t), pct(eff(id, 'p90', t)))}`;
    const tx = uu * r.width;
    p.tip.style.left = (tx > r.width - 220 ? tx - 214 : tx + 12) + 'px';
    p.tip.style.opacity = 1;
    if (this.drag) seek(uu);
  }

  listen() {
    const host = this.host;
    host.addEventListener('pointermove', (ev) => this.hover(ev));
    host.addEventListener('pointerleave', () => { this.p.hv.style.opacity = 0; this.p.tip.style.opacity = 0; });
    host.addEventListener('pointerdown', (ev) => { this.drag = true; host.setPointerCapture(ev.pointerId); pause(); seek(this.uAt(ev)); });
    host.addEventListener('pointerup', () => { this.drag = false; });
  }
}

export function makeChart(host, getId, opt) {
  return new Chart(host, getId, opt);
}
