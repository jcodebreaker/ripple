import { S } from './store.js';
import { U } from './time.js';

export const DURATION_S = 54;

export function play() {
  if (S.u >= 1) S.u = 0;
  S.playing = true;
  S.ended = false;
}

export function pause() { S.playing = false; }

export function toggle() {
  if (S.playing) pause();
  else play();
}

export function seek(u) {
  S.u = Math.max(0, Math.min(1, u));
  S.ended = false;
}

export function jump(t) {
  pause();
  seek(U(t));
}

export function advance(dt) {
  if (!S.playing) return;
  S.u += (dt * S.speed) / DURATION_S;
  if (S.u >= 1) {
    S.u = 1;
    S.playing = false;
    S.ended = true;
  }
}

export function cycleSpeed() {
  S.speed = S.speed === 1 ? 2 : S.speed === 2 ? 0.5 : 1;
  return S.speed;
}
