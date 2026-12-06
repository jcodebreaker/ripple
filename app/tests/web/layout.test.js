import test from 'node:test';
import assert from 'node:assert/strict';
import {
  layoutNetwork, pickNodes, largestRadius, boxOf, nameWidth, labelWidth, BOUNDS, R_MIN, R_MAX, CENTER, VALUE_W,
} from '../../web/js/layout.js';
import { finalSnapshot } from './fixture.js';

const overlaps = (pos) => {
  const list = [...pos.values()];
  const bad = [];
  for (let i = 0; i < list.length; i++) {
    for (let j = i + 1; j < list.length; j++) {
      const d = Math.hypot(list[i].x - list[j].x, list[i].y - list[j].y);
      if (d < list[i].r + list[j].r) bad.push([i, j]);
    }
  }
  return bad;
};

const labelClashes = (pos) => {
  const boxes = [...pos.values()].map(boxOf);
  const bad = [];
  for (let i = 0; i < boxes.length; i++) {
    for (let j = i + 1; j < boxes.length; j++) {
      const a = boxes[i];
      const b = boxes[j];
      if (Math.min(a.x1, b.x1) > Math.max(a.x0, b.x0) && Math.min(a.y1, b.y1) > Math.max(a.y0, b.y0)) bad.push([i, j]);
    }
  }
  return bad;
};

const synthetic = (count) => {
  const nodes = [{ entity_id: 'hub', hop: 0, via_id: null, rank: 0, mcap_usd: 4e12 }];
  const firsts = Math.ceil((count - 1) / 2);
  for (let i = 1; i < count; i++) {
    const first = i <= firsts;
    nodes.push({
      entity_id: 'c' + i, hop: first ? 1 : 2, via_id: first ? 'hub' : 'c' + (1 + ((i - firsts - 1) % firsts)),
      rank: i, mcap_usd: (i % 5 + 1) * 3e11,
    });
  }
  return nodes;
};

const randomTree = (count, next) => {
  const nodes = [{ entity_id: 'hub', hop: 0, via_id: null, rank: 0, mcap_usd: 4e12 }];
  const firsts = 1 + Math.floor(next() * (count - 2));
  for (let i = 1; i < count; i++) {
    const first = i <= firsts;
    const via = first ? 'hub' : 'c' + (1 + Math.floor(next() * firsts));
    nodes.push({ entity_id: 'c' + i, hop: first ? 1 : 2, via_id: via, rank: i, mcap_usd: next() < 0.1 ? null : next() * 3e12 });
  }
  return nodes;
};

const seeded = (seed) => {
  let state = seed;
  return () => {
    state = (state * 1103515245 + 12345) % 2147483648;
    return state / 2147483648;
  };
};

const inBounds = (pos) => [...pos.values()].every((p) => {
  const box = boxOf(p);
  return box.x0 >= BOUNDS.x0 - 34 && box.x1 <= BOUNDS.x1 + 34 && box.y0 >= BOUNDS.y0 && box.y1 <= BOUNDS.y1;
});

const nearestFirstRing = (pos, nodes, id) => {
  const me = pos.get(id);
  const firsts = nodes.filter((n) => n.hop === 1).map((n) => [n.entity_id, pos.get(n.entity_id)]);
  firsts.sort((a, b) => Math.hypot(a[1].x - me.x, a[1].y - me.y) - Math.hypot(b[1].x - me.x, b[1].y - me.y));
  return firsts.map((f) => f[0]);
};

test('the fixture and a crowded 25-node network: no overlap, hub centred, children near their parent', () => {
  const nodes = finalSnapshot().nodes;
  const pos = layoutNetwork(nodes);
  assert.equal(pos.size, 13);
  assert.deepEqual(overlaps(pos), []);
  assert.deepEqual(labelClashes(pos), []);
  assert.deepEqual([pos.get('nvda').x, pos.get('nvda').y], [CENTER.x, CENTER.y]);
  for (const n of nodes.filter((x) => x.hop === 2)) {
    assert.equal(nearestFirstRing(pos, nodes, n.entity_id)[0], n.via_id, n.entity_id);
  }
  const crowd = synthetic(25);
  const crowded = layoutNetwork(crowd);
  assert.equal(crowded.size, 25);
  assert.deepEqual(overlaps(crowded), []);
  for (const n of crowd.filter((x) => x.hop === 2)) {
    assert.ok(nearestFirstRing(crowded, crowd, n.entity_id).slice(0, 3).includes(n.via_id), n.entity_id);
  }
  assert.equal(largestRadius(13), R_MAX);
  assert.ok(largestRadius(25) < R_MAX);
  assert.equal(largestRadius(10000), R_MIN);
});

test('labels never clash from 2 to 25 nodes', () => {
  for (let count = 2; count <= 25; count++) {
    const pos = layoutNetwork(synthetic(count));
    assert.deepEqual(labelClashes(pos), [], `synthetic ${count}`);
    assert.ok(inBounds(pos), `bounds ${count}`);
  }
  const next = seeded(7);
  for (let k = 0; k < 300; k++) {
    const count = 13 + (k % 13);
    assert.deepEqual(labelClashes(layoutNetwork(randomTree(count, next))), [], `random ${k} with ${count} nodes`);
  }
});

const MEASURED = {
  'SUPER MICRO': 106.3, NVIDIA: 56.9, MICROSOFT: 91.6, 'SK HYNIX': 76, TSMC: 43.6, AMD: 37.3, MICRON: 64,
  META: 44.1, BROADCOM: 92.5, ARISTA: 56.5, ASML: 44.5, SAMSUNG: 78.2, VERTIV: 57.7,
};
const NAMES = Object.keys(MEASURED);
const MEASURED_VALUE_W = 72.9;

const realBoxes = (nodes, pos) => nodes.map((n) => {
  const p = pos.get(n.entity_id);
  const w = Math.max(MEASURED[n.short_name.toUpperCase()], MEASURED_VALUE_W);
  return [
    { x0: p.x - p.r, x1: p.x + p.r, y0: p.y - p.r, y1: p.y + p.r },
    { x0: p.x - w / 2, x1: p.x + w / 2, y0: p.y + p.r + 5, y1: p.y + p.r + 42 },
  ];
});

const textClashes = (nodes, pos) => {
  const items = realBoxes(nodes, pos);
  const hit = (a, b) => Math.min(a.x1, b.x1) > Math.max(a.x0, b.x0) && Math.min(a.y1, b.y1) > Math.max(a.y0, b.y0);
  let count = 0;
  for (let i = 0; i < items.length; i++) {
    for (let j = i + 1; j < items.length; j++) {
      if (items[i].some((a) => items[j].some((b) => hit(a, b)))) count += 1;
    }
  }
  return count;
};

const namedTree = (next) => {
  const count = 8 + Math.floor(next() * 8);
  const nodes = randomTree(count, next).map((n) => ({ ...n, short_name: NAMES[Math.floor(next() * NAMES.length)] }));
  return nodes.map((n) => (n.hop === 2 && next() < 0.2 ? { ...n, hop: 3 } : n));
};

test('label widths cover the measured text', () => {
  for (const [name, measured] of Object.entries(MEASURED)) assert.ok(nameWidth(name) >= measured, name);
  assert.ok(VALUE_W >= MEASURED_VALUE_W);
  assert.equal(labelWidth('AMD'), VALUE_W);
  assert.equal(nameWidth(null), 0);
});

test('real names never overlap on the fixture or on random trees of 8 to 15 nodes', () => {
  const next = seeded(12345);
  for (let k = 0; k < 400; k++) {
    const nodes = namedTree(next);
    assert.equal(textClashes(nodes, layoutNetwork(nodes)), 0, `tree ${k}`);
  }
  const fixture = finalSnapshot().nodes;
  assert.equal(textClashes(fixture, layoutNetwork(fixture)), 0);
});

test('pickNodes keeps the top ranked and their ancestors', () => {
  const nodes = synthetic(25);
  const picked = pickNodes(nodes, 12).map((n) => n.entity_id);
  assert.ok(picked.includes('hub'));
  assert.ok(picked.length >= 13);
  for (const id of picked) {
    const n = nodes.find((x) => x.entity_id === id);
    if (n.via_id) assert.ok(picked.includes(n.via_id));
  }
  const deep = [...synthetic(5), { entity_id: 'z', hop: 2, via_id: 'c4', rank: 0.5, mcap_usd: 1 }];
  assert.ok(pickNodes(deep, 1).map((n) => n.entity_id).includes('c4'));
});
