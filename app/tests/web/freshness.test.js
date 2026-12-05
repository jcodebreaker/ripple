import test from 'node:test';
import assert from 'node:assert/strict';
import { createSlotCache } from '../../web/js/slot-cache.js';
import { latest } from '../../web/js/latest.js';

const ONE = { value: 0.12, unit: 'fraction' };

test('slot values are kept per run and snapshot version', () => {
  const cache = createSlotCache();
  cache.view('run_a', 1);
  cache.put('run_a', 1, 's:x', ONE);
  assert.deepEqual(cache.view('run_a', 1).get('s:x'), ONE);
  assert.equal(cache.view('run_a', 2).has('s:x'), false);
  assert.equal(cache.view('run_a', 1).has('s:x'), false);
});

test('a run switch clears slot values', () => {
  const cache = createSlotCache();
  cache.view('run_a', 3);
  cache.put('run_a', 3, 's:x', ONE);
  assert.equal(cache.view('run_b', 3).size, 0);
});

test('a late answer for an old run or version is dropped', () => {
  const cache = createSlotCache();
  cache.view('run_a', 1);
  cache.view('run_b', 1);
  cache.put('run_a', 1, 's:x', ONE);
  cache.put('run_b', 0, 's:x', ONE);
  assert.equal(cache.view('run_b', 1).size, 0);
  assert.equal(createSlotCache().view(null, null).size, 0);
});

test('only the latest request stays current', () => {
  const next = latest();
  const first = next();
  assert.equal(first(), true);
  const second = next();
  assert.equal(first(), false);
  assert.equal(second(), true);
});
