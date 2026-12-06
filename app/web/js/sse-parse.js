export const EVENT_TYPES = [
  'run.started', 'shock.parsed', 'slot.status', 'agent.status', 'evidence.added',
  'edge.updated', 'player.policy', 'sim.snapshot', 'sim.diff', 'narrative.delta',
  'judgement.added', 'run.error', 'run.done',
];

const isObject = (x) => typeof x === 'object' && x !== null && !Array.isArray(x);

export function validEvent(ev) {
  if (!isObject(ev) || typeof ev.run_id !== 'string') return false;
  if (!Number.isInteger(ev.seq) || ev.seq < 1) return false;
  return isObject(ev.event) && EVENT_TYPES.includes(ev.event.type);
}

export function parseEvent(data) {
  let parsed;
  try {
    parsed = JSON.parse(data);
  } catch {
    return null;
  }
  return validEvent(parsed) ? parsed : null;
}

export const isTerminal = (ev) => {
  const type = ev.event.type;
  return type === 'run.done' || (type === 'run.error' && !ev.event.recoverable);
};

export const isNew = (lastSeq, ev) => ev.seq > lastSeq;

const field = (frame, line) => {
  const at = line.indexOf(':');
  if (at <= 0) return;
  const key = line.slice(0, at);
  const value = line.slice(at + 1).replace(/^ /, '');
  if (key === 'data') frame.data = frame.data === undefined ? value : frame.data + '\n' + value;
  else if (key === 'id' || key === 'event') frame[key] = value;
};

export function parseStream(text) {
  const frames = [];
  for (const block of text.replace(/\r\n/g, '\n').split('\n\n')) {
    const frame = {};
    block.split('\n').forEach((line) => field(frame, line));
    if (frame.data !== undefined) frames.push({ id: frame.id ?? null, event: frame.event ?? 'message', data: frame.data });
  }
  return frames;
}

export const RETRY_BASE_MS = 1000;
export const RETRY_CAP_MS = 30000;

export const backoff = (attempt) => Math.min(RETRY_CAP_MS, RETRY_BASE_MS * 2 ** Math.max(0, attempt));

export const outcomeOf = (run) => (run && run.status === 'running' ? 'running' : 'finished');

export const failureOutcome = (err) => (err && err.status === 404 ? 'gone' : 'unknown');

export function nextStep(outcome, attempt, progressed) {
  if (outcome === 'gone') return { stop: true, gone: true };
  if (outcome === 'finished' && !progressed) return { stop: true, gone: false };
  return { stop: false, delay: backoff(attempt) };
}
