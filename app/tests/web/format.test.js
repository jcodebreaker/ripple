import test from 'node:test';
import assert from 'node:assert/strict';
import { sign, pct, pctSup, money, usd, cap, tick } from '../../web/js/format.js';

test('signs, percents and axis ticks use a true minus and a dead zone', () => {
  assert.equal(sign(1), '+');
  assert.equal(sign(-1), '−');
  assert.equal(sign(0.001), '');
  assert.equal(pct(-7.123), '−7.1%');
  assert.equal(pct(2.5, 0), '+3%');
  assert.equal(pctSup(-5.678), '−5<span class="sup">.68</span>%');
  assert.deepEqual([-10, -5, 0, 5].map(tick), ['−10%', '−5%', '0%', '+5%']);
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
