import { $ } from './dom.js';
import { S, hubNode } from './store.js';
import { api } from './api.js';
import { installLogoFallback, setLogos } from './avatar.js';
import { advance } from './playback.js';
import { halfWidth, isProxy, tweening } from './series.js';
import { makeChart } from './chart.js';
import { renderAssumptions, renderHeader, setAssumeHandler } from './header.js';
import { captureDefaults, renderStats } from './stats.js';
import { buildList, initList, markSelection, updateList } from './list.js';
import { buildNetwork, initNetwork, markNetwork, updateNetwork } from './network.js';
import { buildPlayers, markPlayers, updatePlayers } from './players.js';
import { buildTimeline, updateTimeline } from './timeline.js';
import { renderLog } from './research-log.js';
import { onSelect, rebuildDrawerChart, refreshDrawer, updateDrawer } from './drawer.js';
import './company-drawer.js';
import './player-drawer.js';
import './sources.js';
import { initProvenance } from './provenance.js';
import { buildPips, initDock, updateDock } from './dock.js';
import { initKeyboard } from './keyboard.js';
import { toast } from './toast.js';
import { initSidebar, refreshRuns, renderFooter, setLedgerHandler, setRunHandler } from './sidebar.js';
import { showLedger } from './ledger.js';
import { ask, changeAssumption, loadRun, setRebuild } from './run.js';

const hubId = () => { const hub = hubNode(); return hub ? hub.entity_id : null; };

const hero = makeChart($('chart'), hubId, {
  h: 220,
  xlabels: true,
  implied: () => { const hub = hubNode(); return hub ? Math.abs(halfWidth(hub)) : 0; },
  impliedLabel: () => (isProxy(hubNode()) ? 'Usual' : 'Options'),
  impliedVid: () => `n:${hubId()}:b:final`,
});

const rebuild = () => {
  renderHeader();
  renderAssumptions();
  buildList();
  buildNetwork();
  buildPlayers();
  buildTimeline();
  buildPips();
  hero.build();
  refreshDrawer();
  renderLog();
};

let wasTweening = false;
const followTween = () => {
  const now = tweening();
  if (now || wasTweening) { hero.build(); rebuildDrawerChart(); }
  wasTweening = now;
};

const render = () => {
  followTween();
  updateDock();
  renderStats();
  hero.update(S.u);
  updateList();
  updateNetwork();
  updatePlayers();
  updateTimeline();
  updateDrawer();
};

let last = performance.now();
const frame = (now) => {
  const dt = Math.min(0.1, (now - last) / 1000);
  last = now;
  advance(dt);
  if (S.view === 'sim') render();
  requestAnimationFrame(frame);
};

const wire = () => {
  installLogoFallback();
  captureDefaults();
  initSidebar();
  initList();
  initNetwork();
  initDock();
  initKeyboard();
  initProvenance();
  onSelect(() => { markSelection(); markNetwork(); markPlayers(); });
  setRebuild(rebuild);
  setAssumeHandler(changeAssumption);
  setRunHandler((id) => loadRun(id));
  setLedgerHandler(showLedger);
  $('ask').addEventListener('keydown', (ev) => {
    if (ev.key !== 'Enter') return;
    const text = ev.target.value;
    ev.target.value = '';
    ev.target.blur();
    ask(text);
  });
};

const boot = async () => {
  wire();
  rebuild();
  requestAnimationFrame(frame);
  try {
    const [config, manifest] = await Promise.all([api.config(), api.logos()]);
    S.config = config;
    setLogos(manifest);
  } catch (err) {
    toast(err.message, true);
  }
  renderFooter();
  const runs = await refreshRuns();
  if (runs.length) loadRun(runs[0].run_id);
};

boot();
