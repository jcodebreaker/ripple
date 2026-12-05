export const HORIZON = 720;
export const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

export const T = (u) => HORIZON * Math.pow(u, 2.2);
export const U = (t) => Math.pow(Math.max(0, Math.min(HORIZON, t)) / HORIZON, 1 / 2.2);
export const two = (n) => (n < 10 ? '0' : '') + n;

export const human = (t) => {
  if (t < 1) return 'Minute ' + Math.round(t * 60);
  if (t < 48) return 'Hour ' + Math.floor(t);
  return 'Day ' + (Math.floor(t / 24) + 1);
};

export const wallOf = (t) => {
  const w = 16.5 + t;
  return DAYS[Math.floor(w / 24) % 7] + ' ' + two(Math.floor(w % 24)) + ':' + two(Math.floor((w * 60) % 60));
};

export const inTime = (dt) => {
  if (dt < 1) return Math.max(1, Math.round(dt * 60)) + 'm';
  if (dt < 48) return Math.round(dt) + 'h';
  return Math.round(dt / 24) + 'd';
};

export const rel = (t) => {
  if (t < 1) return '+' + Math.round(t * 60) + 'm';
  if (t < 48) return '+' + Math.round(t) + 'h';
  return '+' + Math.round(t / 24) + 'd';
};
