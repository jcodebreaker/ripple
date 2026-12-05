import test from 'node:test';
import assert from 'node:assert/strict';
import { parseVid, resolve, formatValue, renderTemplate, missingRefs, fig, showFig, showFigHtml, clearFig } from '../../web/js/values.js';
import { finalSnapshot } from './fixture.js';

const snapshot = finalSnapshot();
const ctx = { snapshot, extra: new Map([['s:edge:nvda>tsmc:supplier:exposure', { value: 0.12, unit: 'fraction' }]]) };
const tsmc = snapshot.nodes.find((n) => n.entity_id === 'tsmc');

test('every grammar form parses', () => {
  assert.deepEqual(parseVid('n:tsmc:e:p50:3'), { kind: 'n', entity: 'tsmc', field: 'e', q: 'p50', index: 3 });
  assert.equal(parseVid('n:tsmc:e:p50:final').index, 'final');
  assert.equal(parseVid('n:tsmc:t:p90:2').field, 't');
  assert.equal(parseVid('n:tsmc:b:31').field, 'b');
  assert.equal(parseVid('n:tsmc:mcap').field, 'mcap');
  assert.equal(parseVid('s:edge:nvda>tsmc:supplier:exposure').slot, 'edge:nvda>tsmc:supplier:exposure');
  assert.deepEqual(parseVid('p:peer_buyers:hold'), { kind: 'p', player: 'peer_buyers', action: 'hold' });
  assert.deepEqual(parseVid('sc:hold:p'), { kind: 'sc', scenario: 'hold', field: 'p' });
  assert.deepEqual(parseVid('sc:hold:hub'), { kind: 'sc', scenario: 'hold', field: 'hub' });
  assert.deepEqual(parseVid('n:tsmc:d:0'), { kind: 'n', entity: 'tsmc', field: 'd', index: 0 });
  assert.equal(parseVid('n:tsmc:t:p95:final').q, 'p95');
});

test('malformed ids do not parse', () => {
  for (const bad of [null, '', 'x:1', 'n:tsmc', 'n:tsmc:e:p51:1', 'n:tsmc:e:p50:x', 'n:tsmc:t:p25:1', 'n:tsmc:d:x', 'n:tsmc:d:final',
    'n:tsmc:b:z', 'n:tsmc:mcap:1', 'p:only', 'sc:hold:q', 's:']) {
    assert.equal(parseVid(bad), null, String(bad));
  }
});

test('resolves node, slot, player and scenario values', () => {
  assert.deepEqual(resolve(ctx, 'n:tsmc:e:p50:final'), { value: tsmc.effect.p50.at(-1), unit: 'pct' });
  assert.equal(resolve(ctx, 'n:tsmc:t:p10:5').value, tsmc.total.p10[5]);
  assert.equal(resolve(ctx, 'n:tsmc:b:final').value, tsmc.baseline.half_width_80.at(-1));
  assert.deepEqual(resolve(ctx, 'n:tsmc:mcap'), { value: tsmc.mcap_usd, unit: 'usd' });
  assert.equal(resolve(ctx, 's:edge:nvda>tsmc:supplier:exposure').value, 0.12);
  assert.equal(resolve(ctx, 'p:peer_buyers:hold').unit, 'fraction');
  assert.equal(resolve(ctx, 'sc:hold:p').value, snapshot.scenarios[0].probability);
  assert.deepEqual(resolve(ctx, 'sc:hold:hub'), { value: snapshot.scenarios[0].hub_p50_final, unit: 'pct' });
  assert.deepEqual(resolve(ctx, 'n:tsmc:d:0'), { value: tsmc.drivers[0].share, unit: 'fraction' });
  assert.equal(resolve(ctx, 'n:tsmc:t:p95:final').value, tsmc.total.p95.at(-1));
});

test('unknown ids resolve to null', () => {
  assert.equal(resolve(ctx, 'n:nope:mcap'), null);
  assert.equal(resolve(ctx, 'n:tsmc:e:p50:999'), null);
  assert.equal(resolve(ctx, 'p:peer_buyers:dance'), null);
  assert.equal(resolve(ctx, 'p:nobody:hold'), null);
  assert.equal(resolve(ctx, 'sc:none:p'), null);
  assert.equal(resolve(ctx, 'n:tsmc:d:99'), null);
  assert.equal(resolve(ctx, 's:unknown'), null);
  assert.equal(resolve({ snapshot: null }, 'n:tsmc:mcap'), null);
  assert.equal(resolve(ctx, 'garbage'), null);
  const noCap = { snapshot: { ...snapshot, nodes: [{ ...tsmc, mcap_usd: null }] } };
  assert.equal(resolve(noCap, 'n:tsmc:mcap'), null);
});

test('formats by unit', () => {
  assert.equal(formatValue({ value: -2.34, unit: 'pct' }), '−2.3%');
  assert.equal(formatValue({ value: 0.71, unit: 'fraction' }), '71%');
  assert.equal(formatValue({ value: 2e12, unit: 'usd' }), '+$2<span class="sup">.00</span>T');
  assert.equal(formatValue(null), '…');
});

test('templates render figures with data-vid and flag unknown ids', () => {
  const tpl = { text: 'About {{s:edge:nvda>tsmc:supplier:exposure}} of sales; {{p:peer_buyers:hold}} hold; {{s:missing}}.', refs: [] };
  const html = renderTemplate(tpl, ctx);
  assert.match(html, /data-vid="s:edge:nvda&gt;tsmc:supplier:exposure"/);
  assert.match(html, />12%</);
  assert.match(html, /class="num pending" data-vid="s:missing">…</);
  assert.deepEqual(missingRefs(tpl, ctx), ['s:missing']);
  assert.equal(renderTemplate(null, ctx), '');
  assert.deepEqual(missingRefs({}, ctx), []);
  assert.equal(fig('a"b', 'x'), '<span class="num" data-vid="a&quot;b">x</span>');
});

test('template prose is escaped and only bold survives', () => {
  const tpl = { text: '<b>Supply</b> <img src=x onerror=alert(1)> & <script>x</script> <B>no</B> {{n:tsmc:mcap}}', refs: [] };
  const html = renderTemplate(tpl, ctx);
  assert.ok(html.startsWith('<b>Supply</b> &lt;img src=x onerror=alert(1)&gt; &amp; &lt;script&gt;x&lt;/script&gt; &lt;B&gt;no&lt;/B&gt; '));
  assert.match(html, /<span class="num" data-vid="n:tsmc:mcap">/);
  assert.equal(renderTemplate({ text: '<b onclick="x">hi</b>' }, ctx), '&lt;b onclick=&quot;x&quot;&gt;hi</b>');
});

test('figure helpers tag the node they fill', () => {
  const node = { dataset: {}, textContent: '', innerHTML: '' };
  showFig(node, 'n:tsmc:mcap', '$1.2T');
  assert.deepEqual([node.dataset.vid, node.textContent], ['n:tsmc:mcap', '$1.2T']);
  showFigHtml(node, 'n:tsmc:e:p50:3', '1<span class="sup">.00</span>%');
  assert.equal(node.innerHTML, '1<span class="sup">.00</span>%');
  clearFig(node, '—');
  assert.deepEqual([node.dataset.vid, node.textContent], [undefined, '—']);
});
