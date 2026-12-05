import { $, h, setH, setT } from './dom.js';
import { S } from './store.js';
import { T, U, human, wallOf } from './time.js';
import { chapterAt } from './series.js';
import { cycleSpeed, pause, play, seek, toggle } from './playback.js';
import { speedLabel } from './format.js';

const PLAY = '<svg viewBox="0 0 16 16" fill="currentColor"><path d="M5 3.2v9.6c0 .5.5.8.9.5l7-4.8c.4-.3.4-.8 0-1L5.9 2.7c-.4-.3-.9 0-.9.5z"/></svg>';
const PAUSE = '<svg viewBox="0 0 16 16" fill="currentColor"><rect x="4" y="3" width="3" height="10" rx="1"/><rect x="9" y="3" width="3" height="10" rx="1"/></svg>';
const REPLAY = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M3 8a5 5 0 105-5H5.5"/><path d="M7 1L5 3l2 2"/></svg>';
const LABELS = [[0, 'Now'], [24, 'Day 1'], [168, 'Week 1'], [720, 'Day 30']];

export function buildPips() {
  const scrub = $('scrub');
  scrub.querySelectorAll('.pip,.pl').forEach((n) => n.remove());
  const chapters = S.snapshot ? S.snapshot.chapters : [];
  chapters.forEach((c, i) => {
    if (i === 0) return;
    const p = h('<span class="pip"></span>');
    p.style.left = U(c.a_hours) * 100 + '%';
    scrub.appendChild(p);
  });
  LABELS.forEach(([t, s]) => {
    const l = h(`<span class="pl">${s}</span>`);
    l.style.left = U(t) * 100 + '%';
    if (t === 0) l.style.transform = 'none';
    if (t === 720) l.style.transform = 'translateX(-100%)';
    scrub.appendChild(l);
  });
}

export function initDock() {
  const scrub = $('scrub');
  let drag = false;
  const at = (ev) => {
    const r = scrub.getBoundingClientRect();
    return Math.max(0, Math.min(1, (ev.clientX - r.left) / r.width));
  };
  scrub.addEventListener('pointerdown', (ev) => { drag = true; scrub.setPointerCapture(ev.pointerId); pause(); seek(at(ev)); });
  scrub.addEventListener('pointermove', (ev) => { if (drag) seek(at(ev)); });
  scrub.addEventListener('pointerup', () => { drag = false; });
  $('play').addEventListener('click', () => toggle());
  $('restart').addEventListener('click', () => { seek(0); play(); });
  $('spd').textContent = speedLabel(S.speed);
  $('spd').addEventListener('click', () => { $('spd').textContent = speedLabel(cycleSpeed()); });
  buildPips();
}

export function updateDock() {
  const u = S.u;
  const t = T(u);
  setH($('play'), S.playing ? PAUSE : u >= 1 ? REPLAY : PLAY);
  const ch = chapterAt(t);
  setT($('cMain'), human(t) + (ch ? ' · ' + ch.tag : ''));
  setT($('cSub'), wallOf(t) + ' ET');
  $('sFill').style.width = u * 100 + '%';
  $('knob').style.left = u * 100 + '%';
}
