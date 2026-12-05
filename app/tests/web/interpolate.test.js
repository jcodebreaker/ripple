import test from 'node:test';
import assert from 'node:assert/strict';
import { at, nearestIndex, lerp, finalOf } from '../../web/js/interpolate.js';

const grid = [0, 1, 10, 720].map((t, i) => ({ i, t_hours: t }));
const series = [0, -2, -4, -10];

test('linear between grid points and clamped at the ends', () => {
  assert.equal(at(grid, series, -1), 0);
  assert.equal(at(grid, series, 0.5), -1);
  assert.equal(at(grid, series, 5.5), -3);
  assert.equal(at(grid, series, 10), -4);
  assert.equal(at(grid, series, 1000), -10);
  assert.equal(at([], series, 3), 0);
});

test('nearest grid index', () => {
  assert.equal(nearestIndex(grid, -3), 0);
  assert.equal(nearestIndex(grid, 0.4), 0);
  assert.equal(nearestIndex(grid, 0.6), 1);
  assert.equal(nearestIndex(grid, 600), 3);
  assert.equal(nearestIndex(grid, 900), 3);
  assert.equal(nearestIndex([], 3), 0);
});

test('helpers', () => {
  assert.equal(lerp(2, 4, 0.5), 3);
  assert.equal(finalOf([1, 2, 3]), 3);
  assert.equal(finalOf([]), 0);
});
