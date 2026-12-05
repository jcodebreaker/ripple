import { $, esc, link } from './dom.js';
import { S, ctx, nodeById } from './store.js';
import { two } from './time.js';
import { renderTemplate } from './values.js';

const HEAD = '<div class="tr th log"><span>When</span><span>Finding</span><span>Kind</span><span>Source</span></div>';
const KINDS = {
  agent: ['Agent', 'var(--violet)'],
  evidence: ['Evidence', 'var(--teal)'],
  rejected: ['Rejected', 'var(--dn)'],
  link: ['Link', 'var(--acc)'],
  update: ['Update', 'var(--warn)'],
};
const ROLES = {
  structurer: 'Question reader',
  planner: 'Research planner',
  link_researcher: 'Link researcher',
  analogue_researcher: 'Past-events researcher',
  player_profiler: 'Player profiler',
  extractor: 'Quote checker',
};
const CHANGES = { created: 'Found', confirmed: 'Confirmed', revised: 'Revised', rejected: 'Ruled out' };
const QUOTE_MAX = 160;

const nameOf = (id) => {
  const node = nodeById(id);
  return node ? node.short_name : id;
};

const clip = (s) => (s.length > QUOTE_MAX ? s.slice(0, QUOTE_MAX - 1).trimEnd() + '…' : s);

const fromAgent = (e) => ({
  kind: 'agent',
  html: () => esc(e.detail),
  src: () => esc(ROLES[e.role] || e.role),
});

const fromEvidence = (e) => {
  const doc = e.evidence.document;
  const verdict = e.accepted ? '' : ` <span class="rej">Rejected${e.reason ? ': ' + esc(e.reason) : ''}</span>`;
  return {
    kind: e.accepted ? 'evidence' : 'rejected',
    html: () => `<q>${esc(clip(e.evidence.claim.quote))}</q>${verdict}`,
    src: () => link(doc.url, doc.publisher || doc.title),
  };
};

const fromEdge = (e) => ({
  kind: 'link',
  html: () => `${CHANGES[e.change] || 'Updated'} the link from ${esc(nameOf(e.edge.src_id))} to ${esc(nameOf(e.edge.dst_id))}`,
  src: () => esc(e.edge.evidence_ids.length ? 'Filings and reports' : 'Model prior'),
});

const fromDiff = (e) => e.changes.slice(0, 3).map((c) => ({
  kind: 'update',
  html: () => renderTemplate(c.cause, ctx()),
  src: () => esc(nameOf(c.entity_id)),
}));

const BUILDERS = {
  'agent.status': fromAgent,
  'evidence.added': fromEvidence,
  'edge.updated': fromEdge,
  'sim.diff': fromDiff,
};

export function logEvent(ev) {
  const build = BUILDERS[ev.event.type];
  if (!build) return false;
  const ts = new Date(ev.ts);
  if (!S.startedTs) S.startedTs = ts;
  [build(ev.event)].flat().forEach((entry) => S.log.push({ ...entry, ts }));
  return true;
}

const when = (ts) => {
  const since = Math.max(0, Math.round((ts - S.startedTs) / 1000));
  return `<span class="tm"><span class="num">${two(ts.getHours())}:${two(ts.getMinutes())}:${two(ts.getSeconds())}</span>`
    + `<small class="num">+${since}s</small></span>`;
};

const rowHtml = (entry) => {
  const kind = KINDS[entry.kind];
  return `<div class="tr log">${when(entry.ts)}<span class="ev">${entry.html()}</span>`
    + `<span class="kd"><i style="background:${kind[1]}"></i>${kind[0]}</span><span class="src">${entry.src()}</span></div>`;
};

export function renderLog() {
  const host = $('log');
  const empty = '<div class="tr log"><span></span><span class="ev">Research findings appear here as the agents work.</span></div>';
  host.innerHTML = HEAD + (S.log.length ? S.log.map(rowHtml).join('') : empty);
  const hint = $('logHint');
  hint.textContent = S.run && S.run.research_mode === 'offline'
    ? 'Replayed from recorded sources'
    : 'What the research found, as it happens';
}
