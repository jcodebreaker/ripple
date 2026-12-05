import test, { afterEach, beforeEach, mock } from 'node:test';
import assert from 'node:assert/strict';
import { RETRY_CAP_MS, backoff, failureOutcome, nextStep, outcomeOf } from '../../web/js/sse-parse.js';
import { openStream } from '../../web/js/sse.js';

class FakeSource {
  static made = [];

  constructor(url) {
    Object.assign(this, { url, listeners: {}, closed: false });
    FakeSource.made.push(this);
  }

  addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }

  close() { this.closed = true; }

  fire(type, data) { (this.listeners[type] || []).forEach((fn) => fn({ data })); }
}

let status = 200;
let runStatus = 'running';
const flush = () => new Promise((done) => setImmediate(done));
const frame = (seq, type = 'narrative.delta') => JSON.stringify({ run_id: 'run_a', seq, event: { type } });

globalThis.EventSource = FakeSource;
globalThis.fetch = async () => ({
  ok: status === 200,
  status,
  json: async () => (status === 200 ? { run_id: 'run_a', status: runStatus } : { error: { message: 'No run run_a.' } }),
});

beforeEach(() => {
  FakeSource.made = [];
  status = 200;
  runStatus = 'running';
  mock.timers.enable({ apis: ['setTimeout'] });
});

afterEach(() => mock.timers.reset());

test('backoff doubles up to a cap', () => {
  assert.deepEqual([0, 1, 2, 3].map(backoff), [1000, 2000, 4000, 8000]);
  assert.equal(backoff(50), RETRY_CAP_MS);
  assert.deepEqual(nextStep('gone', 0, true), { stop: true, gone: true });
  assert.deepEqual(nextStep('finished', 0, false), { stop: true, gone: false });
  assert.deepEqual(nextStep('finished', 1, true), { stop: false, delay: 2000 });
  assert.deepEqual(nextStep('unknown', 2, false), { stop: false, delay: 4000 });
  assert.equal(outcomeOf({ status: 'done' }), 'finished');
  assert.equal(failureOutcome({ status: 500 }), 'unknown');
});

test('a dropped live stream reconnects with growing delays from the last event', async () => {
  const seen = [];
  openStream('run_a', 0, (ev) => seen.push(ev.seq));
  FakeSource.made[0].fire('narrative.delta', frame(1));
  FakeSource.made[0].fire('error');
  await flush();
  mock.timers.tick(999);
  assert.equal(FakeSource.made.length, 1);
  mock.timers.tick(1);
  assert.match(FakeSource.made[1].url, /after=1$/);
  FakeSource.made[1].fire('error');
  await flush();
  mock.timers.tick(1999);
  assert.equal(FakeSource.made.length, 2);
  mock.timers.tick(1);
  assert.equal(FakeSource.made.length, 3);
  assert.deepEqual(seen, [1]);
});

test('a run that no longer exists stops retrying and reports it', async () => {
  let gone = 0;
  openStream('run_a', 0, () => {}, () => { gone += 1; });
  status = 404;
  FakeSource.made[0].fire('error');
  await flush();
  mock.timers.tick(RETRY_CAP_MS);
  assert.equal(gone, 1);
  assert.equal(FakeSource.made.length, 1);
  assert.equal(FakeSource.made[0].closed, true);
});

test('a finished run with nothing new stops quietly', async () => {
  runStatus = 'done';
  openStream('run_a', 0, () => {});
  FakeSource.made[0].fire('narrative.delta', frame(1));
  FakeSource.made[0].fire('error');
  await flush();
  mock.timers.tick(1000);
  FakeSource.made[1].fire('error');
  await flush();
  mock.timers.tick(RETRY_CAP_MS);
  assert.equal(FakeSource.made.length, 2);
});

test('a terminal event closes the stream and later events are ignored', () => {
  const seen = [];
  const stream = openStream('run_a', 0, (ev) => seen.push(ev.seq));
  FakeSource.made[0].fire('run.done', frame(1, 'run.done'));
  FakeSource.made[0].fire('narrative.delta', frame(2));
  FakeSource.made[0].fire('error');
  assert.deepEqual(seen, [1]);
  assert.equal(stream.lastSeq(), 1);
  assert.equal(FakeSource.made[0].closed, true);
});
