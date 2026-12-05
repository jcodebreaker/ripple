import { S, ctx, resetRun } from './store.js';
import { count } from './format.js';
import { renderTemplate } from './values.js';
import { api } from './api.js';
import { openStream } from './sse.js';
import { play } from './playback.js';
import { toast } from './toast.js';
import { latest } from './latest.js';
import { assumptionValues, optionLabels, renderAssumptions, renderHeader } from './header.js';
import { logEvent, renderLog } from './research-log.js';
import { refreshRuns, renderRecent, showView } from './sidebar.js';

const REFRESH_ON = new Set(['run.started', 'sim.snapshot', 'run.error', 'run.done']);
let stream = null;
let rebuild = () => {};
let pendingFork = false;
const loads = latest();

export const setRebuild = (fn) => { rebuild = fn; };

const plain = (html) => new DOMParser().parseFromString(html, 'text/html').body.textContent;

const finish = (status) => {
  if (S.run) S.run.status = status;
  S.live = false;
  renderHeader();
};

const onGone = () => {
  toast('This run no longer exists on the server.', true);
  finish('error');
};

const onSnapshot = (snapshot) => {
  const first = !S.snapshot;
  S.prev = S.snapshot;
  S.tweenAt = S.prev ? performance.now() : 0;
  S.snapshot = snapshot;
  rebuild();
  if (first && S.u === 0 && !S.playing) play();
  if (pendingFork) {
    pendingFork = false;
    toast(`Re-ran ${count(snapshot.n_runs)} simulations · ${optionLabels(S.shock).join(', ')}`);
  }
};

const onDiff = (event) => {
  S.diffs.push(event);
  if (S.live && event.changes.length) toast(plain(renderTemplate(event.changes[0].cause, ctx())));
};

const HANDLERS = {
  'run.started': (event, ev) => { if (!S.startedTs) S.startedTs = new Date(ev.ts); },
  'shock.parsed': (event) => { S.shock = event.shock; renderHeader(); renderAssumptions(); },
  'slot.status': (event) => { event.slots.forEach((slot) => S.slots.set(slot.slot_id, slot)); },
  'evidence.added': (event) => { S.evidence.set(event.evidence.evidence_id, event); },
  'edge.updated': (event) => { S.edges.set(event.edge.edge_id, event.edge); },
  'sim.snapshot': (event) => onSnapshot(event.snapshot),
  'sim.diff': onDiff,
  'run.error': (event) => { toast(event.message, true); if (!event.recoverable) finish('error'); },
  'run.done': () => finish('done'),
};

const handle = (ev) => {
  S.lastSeq = ev.seq;
  const type = ev.event.type;
  if (HANDLERS[type]) HANDLERS[type](ev.event, ev);
  if (logEvent(ev)) renderLog();
  if (REFRESH_ON.has(type)) refreshRuns();
};

export async function loadRun(runId, fork = false) {
  const isCurrent = loads();
  let run;
  try {
    run = await api.run(runId);
  } catch (err) {
    if (isCurrent()) toast(err.message, true);
    return;
  }
  if (!isCurrent()) return;
  if (stream) stream.close();
  pendingFork = fork;
  if (fork) {
    S.run = run;
    S.live = true;
    S.lastSeq = 0;
  } else {
    resetRun(run);
    S.u = 0;
    S.playing = false;
    rebuild();
    renderLog();
  }
  renderHeader();
  renderAssumptions();
  renderRecent();
  showView('sim');
  stream = openStream(runId, 0, handle, onGone);
}

export async function ask(question) {
  const text = question.trim();
  if (!text) return;
  try {
    const created = await api.start(text);
    await loadRun(created.run_id);
    refreshRuns();
  } catch (err) {
    toast(err.message, true);
  }
}

export async function changeAssumption(key, value) {
  if (!S.run) return;
  const overrides = { ...assumptionValues(), [key]: value };
  try {
    const created = await api.fork(S.run.run_id, overrides);
    await loadRun(created.run_id, true);
    refreshRuns();
  } catch (err) {
    toast(err.message, true);
    renderAssumptions();
  }
}
