export const sign = (v) => {
  if (v > 0.005) return '+';
  if (v < -0.005) return '−';
  return '';
};

export const pct = (v, d = 1) => sign(v) + Math.abs(v).toFixed(d) + '%';

export const pctSup = (v) => {
  const a = Math.abs(v).toFixed(2).split('.');
  return sign(v) + a[0] + '<span class="sup">.' + a[1] + '</span>%';
};

const moneySign = (b) => {
  if (b < -0.05) return '−';
  if (b > 0.05) return '+';
  return '';
};

export const money = (b) => {
  const a = Math.abs(b);
  const s = moneySign(b);
  if (a >= 1000) {
    const p = (a / 1000).toFixed(2).split('.');
    return s + '$' + p[0] + '<span class="sup">.' + p[1] + '</span>T';
  }
  const p = a.toFixed(1).split('.');
  return s + '$' + p[0] + '<span class="sup">.' + p[1] + '</span>B';
};

export const usd = (dollars) => money(dollars / 1e9);

export const cap = (dollars) => {
  const b = dollars / 1e9;
  if (b >= 1000) return '$' + (b / 1000).toFixed(1) + 'T';
  if (b >= 10) return '$' + Math.round(b) + 'B';
  return '$' + b.toFixed(1) + 'B';
};

export const share = (f) => {
  const p = f * 100;
  if (p > 0 && p < 1) return p.toFixed(1) + '%';
  return Math.round(p) + '%';
};

export const band = (w) => '±' + Math.abs(w).toFixed(1) + '%';

export const bandSup = (w) => '±' + pctSup(Math.abs(w)).replace(/^[+−]/, '');

export const tenths = (x) => Math.round(x * 10) / 10;

export const speedLabel = (speed) => speed + '×';

export const tick = (g) => (g === 0 ? '0' : sign(g) + Math.abs(g)) + '%';

export const count = (n) => Math.round(n).toLocaleString('en-US');

export const colOf = (v) => {
  if (v < -0.05) return 'var(--dn)';
  if (v > 0.05) return 'var(--up)';
  return 'var(--t3)';
};
