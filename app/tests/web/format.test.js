import test from 'node:test';
import assert from 'node:assert/strict';
import { sign, pct, pctSup, money, usd, cap, share, count, colOf, tick } from '../../web/js/format.js';

test('signs use a true minus and a dead zone', () => {
  assert.equal(sign(1), '+');
  assert.equal(sign(-1), '−');
  assert.equal(sign(0.001), '');
});

test('percent formats', () => {
  assert.equal(pct(-7.123), '−7.1%');
  assert.equal(pct(2.5, 0), '+3%');
  assert.equal(pctSup(-5.678), '−5<span class="sup">.68</span>%');
});

test('money in billions and trillions', () => {
  assert.equal(money(-250), '−$250<span class="sup">.0</span>B');
  assert.equal(money(4400), '+$4<span class="sup">.40</span>T');
  assert.equal(money(0), '$0<span class="sup">.0</span>B');
  assert.equal(usd(-3.2e9), '−$3<span class="sup">.2</span>B');
  assert.equal(cap(4.4e12), '$4.4T');
  assert.equal(cap(2.4e11), '$240B');
  assert.equal(cap(4.5e9), '$4.5B');
});

test('shares, counts and colours', () => {
  assert.equal(share(0.12), '12%');
  assert.equal(share(0.004), '0.4%');
  assert.equal(count(10000), '10,000');
  assert.equal(colOf(-1), 'var(--dn)');
  assert.equal(colOf(1), 'var(--up)');
  assert.equal(colOf(0), 'var(--t3)');
});

test('axis ticks are whole percentages with a true minus', () => {
  assert.deepEqual([-10, -5, 0, 5].map(tick), ['−10%', '−5%', '0%', '+5%']);
});
