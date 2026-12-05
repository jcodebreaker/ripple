import { $, esc, h } from './dom.js';
import { S } from './store.js';
import { count } from './format.js';
import { api } from './api.js';
import { toast } from './toast.js';
import { select } from './drawer.js';
import { latest } from './latest.js';

const SOON = 'Not in this build';
const FOOT = 'Research prototype. Prices from Yahoo Finance (unofficial). Ranges use a volatility proxy, not options data. Not investment advice.';
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
let onOpenRun = () => {};
let onShowLedger = () => {};
const refreshes = latest();

export const setRunHandler = (fn) => { onOpenRun = fn; };
export const setLedgerHandler = (fn) => { onShowLedger = fn; };

const dateOf = (iso) => {
  const d = new Date(iso);
  return `${MONTHS[d.getMonth()]} ${d.getDate()}`;
};

const subtitle = (run) => {
  if (run.status === 'running') return 'Running' + (run.n_runs ? ' · ' + count(run.n_runs) + ' runs' : '');
  if (run.status === 'error') return 'Could not finish · ' + dateOf(run.created_at);
  return dateOf(run.created_at);
};

export function renderRecent() {
  const host = $('recent');
  host.innerHTML = '';
  S.runs.forEach((run) => {
    const on = S.run && S.run.run_id === run.run_id;
    const b = h(`<button class="${on ? 'on' : ''}"><span class="${run.status === 'running' ? 'live' : 'idle'}"></span>`
      + `<span class="rt${run.status === 'error' ? ' fail' : ''}">${esc(run.title || run.question)}<small>${esc(subtitle(run))}</small></span></button>`);
    b.addEventListener('click', () => onOpenRun(run.run_id));
    host.appendChild(b);
  });
  if (!S.runs.length) host.innerHTML = '<div class="empty">No what-ifs yet</div>';
}

export async function refreshRuns() {
  const isCurrent = refreshes();
  let runs;
  try {
    runs = await api.runs();
  } catch (err) {
    if (isCurrent()) toast(err.message, true);
    return S.runs;
  }
  if (!isCurrent()) return S.runs;
  S.runs = runs;
  renderRecent();
  return S.runs;
}

export function renderFooter() {
  const config = S.config;
  const lines = [FOOT];
  if (config && config.research_mode === 'offline') lines.push('Research replayed from recorded sources.');
  if (config && config.uses_fakes) lines.push('Running on a small synthetic dataset for development.');
  $('foot').innerHTML = lines.map((l) => `<p>${esc(l)}</p>`).join('');
  $('modeTag').textContent = config && config.research_mode === 'live' ? 'Live' : 'Offline';
  const example = config && config.example_questions[0];
  if (example) $('ask').placeholder = 'Ask a what-if… e.g. ' + example;
  $('coCount').textContent = config ? String(config.universe_size) : '';
}

export function showView(view) {
  S.view = view;
  $('simView').hidden = view !== 'sim';
  $('ledgerView').hidden = view !== 'rec';
  $('dock').hidden = view !== 'sim';
  $('nav').querySelectorAll('button').forEach((b) => b.classList.toggle('on', b.dataset.k === view));
  $('main').scrollTop = 0;
}

const onNav = (key) => {
  if (key === 'sim') { showView('sim'); return; }
  if (key === 'rec') { select(null); showView('rec'); onShowLedger(); return; }
  if (key === 'src') { showView('sim'); select({ type: 'src' }); return; }
  toast(SOON);
};

export function initSidebar() {
  $('nav').querySelectorAll('button').forEach((b) => b.addEventListener('click', () => onNav(b.dataset.k)));
  document.querySelectorAll('[data-soon]').forEach((b) => b.addEventListener('click', () => toast(SOON)));
  $('sourcesPill').addEventListener('click', () => select({ type: 'src' }));
  $('crumbHome').addEventListener('click', () => showView('sim'));
  $('ledgerBack').addEventListener('click', () => showView('sim'));
  $('main').addEventListener('scroll', () => $('top').classList.toggle('scrolled', $('main').scrollTop > 4));
}
