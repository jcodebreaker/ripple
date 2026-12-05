import test from 'node:test';
import assert from 'node:assert/strict';
import { T, U, human, wallOf, inTime, rel, two } from '../../web/js/time.js';

test('T and U are inverse on the playback curve', () => {
  assert.equal(T(0), 0);
  assert.equal(T(1), 720);
  for (const u of [0.1, 0.37, 0.8]) assert.ok(Math.abs(U(T(u)) - u) < 1e-9);
  assert.equal(U(-5), 0);
  assert.equal(U(9999), 1);
});

test('human labels minutes, hours and days', () => {
  assert.equal(human(0.5), 'Minute 30');
  assert.equal(human(17.2), 'Hour 17');
  assert.equal(human(72), 'Day 4');
});

test('wall clock starts Monday 16:30', () => {
  assert.equal(wallOf(0), 'Mon 16:30');
  assert.equal(wallOf(17), 'Tue 09:30');
  assert.equal(wallOf(23.5), 'Tue 16:00');
  assert.equal(two(7), '07');
});

test('relative times', () => {
  assert.equal(inTime(0.001), '1m');
  assert.equal(inTime(5), '5h');
  assert.equal(inTime(96), '4d');
  assert.equal(rel(0.5), '+30m');
  assert.equal(rel(6), '+6h');
  assert.equal(rel(240), '+10d');
});
