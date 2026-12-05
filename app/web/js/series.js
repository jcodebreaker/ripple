import { S } from './store.js';
import { at, finalOf, lerp, nearestIndex } from './interpolate.js';
import { HORIZON } from './time.js';

const TWEEN_MS = 600;
const ease = (k) => 1 - Math.pow(1 - k, 3);

export const tweenK = () => (S.prev && S.tweenAt ? Math.min(1, (performance.now() - S.tweenAt) / TWEEN_MS) : 1);

export const tweening = () => tweenK() < 1;

const pick = (node, key) => (key.startsWith('t') ? node.total[key.slice(1)] : node.effect[key]);

const raw = (snapshot, id, key, t) => {
  const node = snapshot && snapshot.nodes.find((n) => n.entity_id === id);
  if (!node) return null;
  if (t < node.onset_hours) return 0;
  return at(snapshot.grid, pick(node, key), t);
};

export function eff(id, key, t) {
  const current = raw(S.snapshot, id, key, t);
  if (current === null) return 0;
  const k = tweenK();
  if (k >= 1) return current;
  const old = raw(S.prev, id, key, t);
  return old === null ? current : lerp(old, current, ease(k));
}

export const fin = (id, key = 'p50') => eff(id, key, HORIZON);

export const idx = (t) => (S.snapshot ? nearestIndex(S.snapshot.grid, t) : 0);

export const vidE = (id, q, t) => `n:${id}:e:${q}:${t >= HORIZON ? 'final' : idx(t)}`;

export const vidT = (id, q) => `n:${id}:t:${q}:final`;

export const halfWidth = (node) => finalOf(node.baseline.half_width_80);

export const isProxy = (node) => node.baseline.source === 'proxy_ewma_realised';

export const reached = (node, t) => t >= node.onset_hours;

export const chapterAt = (t) => {
  const list = S.snapshot ? S.snapshot.chapters : [];
  return list.find((c) => t >= c.a_hours && t < c.b_hours) || list[list.length - 1] || null;
};
