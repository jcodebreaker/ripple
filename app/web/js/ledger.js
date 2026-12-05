import { $, esc } from './dom.js';
import { S } from './store.js';
import { count } from './format.js';
import { api } from './api.js';

const HEAD = '<div class="tr th led"><span>When</span><span>Question</span><span>Runs</span><span>Mode</span><span>Hash</span><span>Chain</span></div>';
const VERDICTS = {
  PASS: 'The kill test passed: the links between companies predict real moves better than chance.',
  FAIL: 'The kill test failed: the links between companies did not beat chance on past events.',
  INCONCLUSIVE: 'The kill test was inconclusive: too few past events to tell.',
};

const whenOf = (iso) => {
  const d = new Date(iso);
  return `<span class="tm"><span class="num">${d.toISOString().slice(0, 10)}</span><small class="num">${d.toISOString().slice(11, 16)} UTC</small></span>`;
};

const runsOf = (entry) => {
  const run = S.runs.find((r) => r.run_id === entry.run_id);
  return run && run.n_runs ? count(run.n_runs) : '—';
};

const rowHtml = (entry, chainOk) => `<div class="tr led">${whenOf(entry.created_at)}<span class="ev">${esc(entry.question)}</span>`
  + `<span class="num">${runsOf(entry)}</span><span>${entry.research_mode === 'live' ? 'Live' : 'Offline'}</span>`
  + `<span class="num">${esc(entry.entry_hash.slice(0, 10))}</span>`
  + `<span class="kd"><i style="background:${chainOk ? 'var(--up)' : 'var(--dn)'}"></i>${chainOk ? 'Intact' : 'Broken'}</span></div>`;

const verdictLine = (verdict) => {
  if (!verdict) return 'Kill test: not run yet on this machine.';
  return VERDICTS[verdict] || 'Kill test verdict: ' + verdict + '.';
};

export async function showLedger() {
  $('ledgerMeta').textContent = 'Loading the ledger…';
  try {
    const view = await api.ledger();
    const n = view.entries.length;
    $('ledgerMeta').textContent = `${n} ${n === 1 ? 'forecast' : 'forecasts'} recorded · chain ${view.chain_ok ? 'verified' : 'broken'}`;
    $('ledgerTbl').innerHTML = HEAD + (n
      ? view.entries.map((e) => rowHtml(e, view.chain_ok)).join('')
      : '<div class="tr led"><span></span><span class="ev">Finished runs are recorded here.</span></div>');
  } catch (err) {
    $('ledgerMeta').textContent = err.message;
  }
  $('verdict').textContent = verdictLine(S.config ? S.config.killtest_verdict : null);
}
