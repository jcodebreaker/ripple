import test from 'node:test';
import assert from 'node:assert/strict';

const element = () => ({
  classList: { add() {}, remove() {} },
  setAttribute() {},
  addEventListener() {},
  scrollTop: 0,
});
const nodes = { drawer: element(), dx: element(), db: element() };
globalThis.document = { getElementById: (id) => nodes[id], body: element() };

const { S, ctx, origin, resetRun, slotCache } = await import('../../web/js/store.js');
const { currentToken, registerDrawer, select, updateDrawer } = await import('../../web/js/drawer.js');

const snapshotOf = (runId, version) => ({ run_id: runId, version, nodes: [] });
let updates = 0;
registerDrawer('co', () => ({ update: () => { updates += 1; } }));

test('switching runs closes the drawer and stops its updates', () => {
  resetRun({ run_id: 'run_msft', status: 'done' });
  S.snapshot = snapshotOf('run_msft', 2);
  select({ type: 'co', id: 'amd' });
  const before = currentToken();
  updateDrawer();
  assert.equal(updates, 1);
  resetRun({ run_id: 'run_nvda', status: 'done' });
  assert.equal(S.sel, null);
  assert.ok(currentToken() > before);
  updateDrawer();
  assert.equal(updates, 1);
});

test('during a fork, figures resolve against the run and version that drew them', () => {
  resetRun({ run_id: 'run_parent', status: 'done' });
  S.snapshot = snapshotOf('run_parent', 3);
  slotCache.put('run_parent', 3, 's:x', { value: 0.1, unit: 'fraction' });
  ctx();
  slotCache.put('run_parent', 3, 's:x', { value: 0.1, unit: 'fraction' });
  S.run = { run_id: 'run_fork', status: 'running' };
  assert.deepEqual(origin(), { runId: 'run_parent', version: 3 });
  assert.equal(ctx().extra.get('s:x').value, 0.1);
  S.snapshot = snapshotOf('run_fork', 1);
  assert.deepEqual(origin(), { runId: 'run_fork', version: 1 });
  assert.equal(ctx().extra.size, 0);
  S.snapshot = null;
  assert.equal(origin(), null);
});
