import test from 'node:test';
import assert from 'node:assert/strict';
import { parseEvent, parseStream, isTerminal, isNew, validEvent } from '../../web/js/sse-parse.js';
import { fixtureEvents } from './fixture.js';

const toWire = (events) => events.map((e) => `id: ${e.seq}\nevent: ${e.event.type}\ndata: ${JSON.stringify(e)}\n\n`).join('');

test('parses the recorded stream frame by frame', () => {
  const events = fixtureEvents();
  const frames = parseStream(': hello\n\n' + toWire(events) + 'event: ping\ndata: {}\n\n');
  assert.equal(frames.length, events.length + 1);
  const parsed = frames.filter((f) => f.event !== 'ping').map((f) => parseEvent(f.data));
  assert.deepEqual(parsed.map((e) => e.seq), events.map((e) => e.seq));
  assert.equal(frames[0].id, '1');
  assert.equal(frames.at(-1).id, null);
});

test('multi-line data and CRLF', () => {
  const frames = parseStream('data: a\r\ndata: b\r\n\r\n');
  assert.equal(frames[0].data, 'a\nb');
  assert.equal(frames[0].event, 'message');
});

test('rejects malformed payloads', () => {
  assert.equal(parseEvent('{nope'), null);
  assert.equal(parseEvent('{}'), null);
  assert.equal(parseEvent('{"run_id":"r","seq":0,"event":{"type":"run.done"}}'), null);
  assert.equal(parseEvent('{"run_id":"r","seq":1,"event":{"type":"other"}}'), null);
  assert.equal(validEvent([]), false);
  assert.ok(parseEvent('{"run_id":"r","seq":2,"event":{"type":"run.done"}}'));
});

test('terminal events and dedupe', () => {
  const done = { seq: 4, event: { type: 'run.done' } };
  assert.ok(isTerminal(done));
  assert.ok(isTerminal({ seq: 1, event: { type: 'run.error', recoverable: false } }));
  assert.ok(!isTerminal({ seq: 1, event: { type: 'run.error', recoverable: true } }));
  assert.ok(isNew(3, done));
  assert.ok(!isNew(4, done));
});
