export const CENTER = { x: 450, y: 280 };
export const RINGS = [{ rx: 0, ry: 0 }, { rx: 205, ry: 172 }, { rx: 365, ry: 200 }];
export const BOUNDS = { x0: 70, x1: 830, y0: 100, y1: 455 };
export const R_MIN = 15;
export const R_MAX = 36;
const PAD = 10;
const PASSES = 400;
const ROOMY = 13;
const STEP = 4;
const SEARCH_RINGS = 150;

export const radiusFor = (mcap, maxCap, top = R_MAX) => {
  if (!mcap || !maxCap) return R_MIN;
  const r = R_MIN + (top - R_MIN) * Math.sqrt(Math.max(0, mcap) / maxCap);
  return Math.max(R_MIN, Math.min(top, r));
};

export const largestRadius = (count) => Math.max(R_MIN, Math.min(R_MAX, R_MAX * Math.sqrt(ROOMY / Math.max(1, count))));

export function pickNodes(nodes, limit = 12) {
  const byId = new Map(nodes.map((n) => [n.entity_id, n]));
  const hub = nodes.filter((n) => n.hop === 0);
  const top = nodes.filter((n) => n.hop > 0).sort((a, b) => a.rank - b.rank).slice(0, limit);
  const keep = new Set([...hub, ...top].map((n) => n.entity_id));
  top.forEach((n) => {
    let via = n.via_id;
    while (via && byId.has(via) && !keep.has(via)) {
      keep.add(via);
      via = byId.get(via).via_id;
    }
  });
  return nodes.filter((n) => keep.has(n.entity_id));
}

const ringOf = (n) => Math.min(2, n.hop);

const rootOf = (n, byId) => {
  let cur = n;
  while (cur.hop > 1 && cur.via_id && byId.has(cur.via_id)) cur = byId.get(cur.via_id);
  return cur.entity_id;
};

const pointOn = (ring, angle) => ({
  x: CENTER.x + RINGS[ring].rx * Math.cos(angle),
  y: CENTER.y + RINGS[ring].ry * Math.sin(angle),
});

const groupsOf = (outer, roots) => {
  const groups = new Map();
  outer.forEach((n) => {
    const key = roots.get(n.entity_id);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(n);
  });
  return groups;
};

const sectors = (inner, groups) => {
  const weights = inner.map((n) => 1 + 1.2 * (groups.get(n.entity_id) || []).length);
  const total = weights.reduce((a, b) => a + b, 0) || 1;
  const out = new Map();
  let start = Math.PI;
  inner.forEach((n, i) => {
    const width = (2 * Math.PI * weights[i]) / total;
    out.set(n.entity_id, { angle: start + width / 2, width });
    start += width;
  });
  return out;
};

const ringAngles = (inner, outer, roots) => {
  const groups = groupsOf(outer, roots);
  const slots = sectors(inner, groups);
  const angles = new Map([...slots].map(([id, s]) => [id, s.angle]));
  groups.forEach((members, key) => {
    const slot = slots.get(key) || { angle: 0, width: 1 };
    const step = Math.min(0.32, slot.width / (members.length + 0.5));
    members.forEach((n, i) => angles.set(n.entity_id, slot.angle + (i - (members.length - 1) / 2) * step));
  });
  return angles;
};

export const LABEL_H = 42;
export const VALUE_W = 74;
const VIEW_X = { x0: 34, x1: 886 };
const CHAR_W = 11;
const TEXT_MARGIN = 1.04;
const CHAR_WIDTHS = {
  I: 5.4, ' ': 5, '.': 4.5, ',': 4.5, J: 7.5, C: 12.3, D: 12.3, G: 12.3, O: 12.3, Q: 12.3, M: 14.3, W: 15.1,
};

export const nameWidth = (name) => TEXT_MARGIN * [...String(name ?? '').toUpperCase()]
  .reduce((sum, ch) => sum + (CHAR_WIDTHS[ch] ?? CHAR_W), 0);

export const labelWidth = (name) => Math.max(VALUE_W, nameWidth(name));

const halfOf = (p) => Math.max(p.r, (p.w ?? VALUE_W) / 2);

export const boxOf = (p) => {
  const half = halfOf(p);
  return { x0: p.x - half, x1: p.x + half, y0: p.y - p.r, y1: p.y + p.r + LABEL_H };
};

const clamp = (p) => {
  if (p.fixed) return;
  const half = halfOf(p);
  const x0 = Math.max(BOUNDS.x0 + p.r, VIEW_X.x0 + half);
  const x1 = Math.min(BOUNDS.x1 - p.r, VIEW_X.x1 - half);
  p.x = Math.max(x0, Math.min(x1, p.x));
  p.y = Math.max(BOUNDS.y0 + p.r, Math.min(BOUNDS.y1 - p.r - LABEL_H, p.y));
};

const shift = (p, axis, delta) => {
  if (p.fixed) return;
  p[axis] += delta;
  clamp(p);
};

const overlap = (a, b) => {
  const A = boxOf(a);
  const B = boxOf(b);
  return {
    x: Math.min(A.x1, B.x1) - Math.max(A.x0, B.x0) + PAD / 2,
    y: Math.min(A.y1, B.y1) - Math.max(A.y0, B.y0) + PAD / 2,
  };
};

const push = (a, b, axis, amount) => {
  const share = a.fixed || b.fixed ? 1 : 0.5;
  const dir = b[axis] >= a[axis] ? 1 : -1;
  shift(a, axis, -dir * amount * share);
  shift(b, axis, dir * amount * share);
};

const separate = (a, b) => {
  const first = overlap(a, b);
  if (first.x <= 0 || first.y <= 0) return false;
  const axis = first.x < first.y ? 'x' : 'y';
  push(a, b, axis, first[axis]);
  const left = overlap(a, b);
  const other = axis === 'x' ? 'y' : 'x';
  if (left.x > 0 && left.y > 0) push(a, b, other, left[other]);
  return true;
};

const relax = (points) => {
  for (let pass = 0; pass < PASSES; pass++) {
    let moved = false;
    for (let i = 0; i < points.length; i++) {
      for (let j = i + 1; j < points.length; j++) moved = separate(points[i], points[j]) || moved;
    }
    if (!moved) return;
  }
};

const hits = (a, b) => {
  const o = overlap(a, b);
  return o.x > PAD / 2 && o.y > PAD / 2;
};

function* spotsAround(p) {
  for (let ring = 1; ring <= SEARCH_RINGS; ring++) {
    const count = 8 * ring;
    for (let k = 0; k < count; k++) {
      const angle = (2 * Math.PI * k) / count;
      yield { x: p.x + Math.cos(angle) * ring * STEP, y: p.y + Math.sin(angle) * ring * STEP };
    }
  }
}

const moveToFreeSpot = (p, placed) => {
  for (const spot of spotsAround(p)) {
    const trial = { ...p, ...spot };
    clamp(trial);
    if (!placed.some((q) => hits(trial, q))) {
      p.x = trial.x;
      p.y = trial.y;
      return;
    }
  }
};

const settle = (points) => {
  const placed = [];
  [...points].sort((a, b) => a.ring - b.ring).forEach((p) => {
    if (!p.fixed && placed.some((q) => hits(p, q))) moveToFreeSpot(p, placed);
    placed.push(p);
  });
};

export function layoutNetwork(nodes) {
  const byId = new Map(nodes.map((n) => [n.entity_id, n]));
  const maxCap = Math.max(1, ...nodes.map((n) => n.mcap_usd || 0));
  const top = largestRadius(nodes.length);
  const inner = nodes.filter((n) => ringOf(n) === 1).sort((a, b) => a.rank - b.rank);
  const outer = nodes.filter((n) => ringOf(n) === 2).sort((a, b) => a.rank - b.rank);
  const roots = new Map(outer.map((n) => [n.entity_id, rootOf(n, byId)]));
  const angles = ringAngles(inner, outer, roots);
  const points = nodes.map((n) => {
    const ring = ringOf(n);
    const at = ring === 0 ? CENTER : pointOn(ring, angles.get(n.entity_id) || 0);
    const w = labelWidth(n.short_name ?? n.name);
    return { id: n.entity_id, ring, x: at.x, y: at.y, r: radiusFor(n.mcap_usd, maxCap, top), w, fixed: ring === 0 };
  });
  points.forEach(clamp);
  relax(points);
  settle(points);
  return new Map(points.map((p) => [p.id, { x: p.x, y: p.y, r: p.r, w: p.w, ring: p.ring }]));
}
