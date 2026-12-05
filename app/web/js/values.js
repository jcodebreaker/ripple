import { esc, setH, setT, setVid } from './dom.js';
import { pct, share, usd } from './format.js';

export const QUANTILES = ['p05', 'p10', 'p25', 'p50', 'p75', 'p90', 'p95'];
export const TOTAL_QUANTILES = ['p05', 'p10', 'p50', 'p90', 'p95'];
const TOKEN = /\{\{([^{}]+)\}\}/g;
const BOLD = /&lt;(\/?)b&gt;/g;

const indexOf = (raw) => {
  if (raw === 'final') return 'final';
  return /^\d+$/.test(raw) ? Number(raw) : null;
};

const quantileRef = (allowed) => (entity, field, [q, raw]) => {
  const index = indexOf(raw);
  return allowed.includes(q) && index !== null ? { kind: 'n', entity, field, q, index } : null;
};

const NODE_FIELDS = {
  mcap: { size: 0, read: (entity, field) => ({ kind: 'n', entity, field }) },
  e: { size: 2, read: quantileRef(QUANTILES) },
  t: { size: 2, read: quantileRef(TOTAL_QUANTILES) },
  b: { size: 1, read: (entity, field, [raw]) => (indexOf(raw) === null ? null : { kind: 'n', entity, field, index: indexOf(raw) }) },
  d: { size: 1, read: (entity, field, [raw]) => (/^\d+$/.test(raw) ? { kind: 'n', entity, field, index: Number(raw) } : null) },
};

const parseNode = (parts) => {
  const [, entity, field, ...rest] = parts;
  const spec = Object.hasOwn(NODE_FIELDS, field) ? NODE_FIELDS[field] : null;
  if (!entity || !spec || rest.length !== spec.size) return null;
  return spec.read(entity, field, rest);
};

const parseSlot = (parts, vid) => (vid.length > 2 ? { kind: 's', slot: vid.slice(2) } : null);

const parsePlayer = (parts) => (parts.length === 3 && parts[1] && parts[2]
  ? { kind: 'p', player: parts[1], action: parts[2] } : null);

const parseScenario = (parts) => (parts.length === 3 && parts[1] && (parts[2] === 'p' || parts[2] === 'hub')
  ? { kind: 'sc', scenario: parts[1], field: parts[2] } : null);

const PARSERS = { n: parseNode, s: parseSlot, p: parsePlayer, sc: parseScenario };

export function parseVid(vid) {
  if (typeof vid !== 'string') return null;
  const parts = vid.split(':');
  return Object.hasOwn(PARSERS, parts[0]) ? PARSERS[parts[0]](parts, vid) : null;
}

const pick = (series, index) => {
  if (!Array.isArray(series) || !series.length) return null;
  const i = index === 'final' ? series.length - 1 : index;
  return i < series.length ? series[i] : null;
};

const nodeValue = (node, ref) => {
  if (ref.field === 'mcap') return node.mcap_usd === null ? null : { value: node.mcap_usd, unit: 'usd' };
  if (ref.field === 'd') {
    const driver = node.drivers[ref.index];
    return driver ? { value: driver.share, unit: 'fraction' } : null;
  }
  const source = { e: node.effect, t: node.total }[ref.field];
  const series = ref.field === 'b' ? node.baseline.half_width_80 : source[ref.q];
  const value = pick(series, ref.index);
  return value === null ? null : { value, unit: 'pct' };
};

const playerShare = (snapshot, ref) => {
  const result = snapshot.players.find((p) => p.player.player_id === ref.player);
  const found = result && result.histogram.find((h) => h.action_id === ref.action);
  return found ? { value: found.share, unit: 'fraction' } : null;
};

const scenarioProb = (snapshot, ref) => {
  const found = snapshot.scenarios.find((s) => s.scenario_id === ref.scenario);
  if (!found) return null;
  return ref.field === 'hub' ? { value: found.hub_p50_final, unit: 'pct' } : { value: found.probability, unit: 'fraction' };
};

export function resolve(ctx, vid) {
  const ref = parseVid(vid);
  if (!ref) return null;
  if (ref.kind === 's') return (ctx.extra && ctx.extra.get(vid)) || null;
  const snapshot = ctx.snapshot;
  if (!snapshot) return null;
  if (ref.kind === 'p') return playerShare(snapshot, ref);
  if (ref.kind === 'sc') return scenarioProb(snapshot, ref);
  const node = snapshot.nodes.find((n) => n.entity_id === ref.entity);
  return node ? nodeValue(node, ref) : null;
}

export function formatValue(res) {
  if (!res) return '…';
  if (res.unit === 'usd') return usd(res.value);
  if (res.unit === 'pct') return pct(res.value);
  return share(res.value);
}

export const fig = (vid, html, cls = '') => `<span class="num${cls ? ' ' + cls : ''}" data-vid="${esc(vid)}">${html}</span>`;

export const showFig = (node, vid, text) => {
  setVid(node, vid);
  setT(node, text);
};

export const showFigHtml = (node, vid, html) => {
  setVid(node, vid);
  setH(node, html);
};

export const clearFig = (node, text) => {
  delete node.dataset.vid;
  setT(node, text);
};

const prose = (text) => esc(text).replace(BOLD, '<$1b>');

const figureFor = (ctx, vid) => {
  const res = resolve(ctx, vid);
  return fig(vid, formatValue(res), res ? '' : 'pending');
};

export function renderTemplate(tpl, ctx) {
  if (!tpl || typeof tpl.text !== 'string') return '';
  return tpl.text.split(TOKEN).map((part, i) => (i % 2 ? figureFor(ctx, part) : prose(part))).join('');
}

export function missingRefs(tpl, ctx) {
  if (!tpl || typeof tpl.text !== 'string') return [];
  const ids = [...tpl.text.matchAll(TOKEN)].map((m) => m[1]);
  return [...new Set(ids)].filter((vid) => resolve(ctx, vid) === null);
}
