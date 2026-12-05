import { createSlotCache } from './slot-cache.js';

export const S = {
  u: 0,
  playing: false,
  speed: 1,
  ended: false,
  sel: null,
  all: false,
  view: 'sim',
  config: null,
  runs: [],
  run: null,
  shock: null,
  snapshot: null,
  prev: null,
  tweenAt: 0,
  slots: new Map(),
  edges: new Map(),
  evidence: new Map(),
  log: [],
  diffs: [],
  lastSeq: 0,
  startedTs: null,
  live: false,
};

const runSwitchHooks = [];

export const onRunSwitch = (fn) => { runSwitchHooks.push(fn); };

export function resetRun(run) {
  Object.assign(S, {
    run, shock: null, snapshot: null, prev: null, tweenAt: 0, sel: null, all: false,
    log: [], diffs: [], lastSeq: 0, startedTs: null, live: run ? run.status === 'running' : false,
  });
  S.slots = new Map();
  S.edges = new Map();
  S.evidence = new Map();
  runSwitchHooks.forEach((fn) => fn());
}

export const slotCache = createSlotCache();

export const origin = () => (S.snapshot ? { runId: S.snapshot.run_id, version: S.snapshot.version } : null);

export const ctx = () => {
  const from = origin();
  return { snapshot: S.snapshot, extra: slotCache.view(from && from.runId, from && from.version) };
};

export const hubNode = () => (S.snapshot ? S.snapshot.nodes.find((n) => n.hop === 0) : null);

export const nodeById = (id) => (S.snapshot ? S.snapshot.nodes.find((n) => n.entity_id === id) : null);

export const others = () => (S.snapshot ? S.snapshot.nodes.filter((n) => n.hop > 0).sort((a, b) => a.rank - b.rank) : []);
