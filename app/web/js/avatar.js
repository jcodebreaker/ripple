import { el, esc } from './dom.js';

const LOGO_DIR = '/assets/logos/';
let logos = {};

export const setLogos = (manifest) => { logos = manifest && typeof manifest === 'object' ? manifest : {}; };

export const hueOf = (id) => {
  let hash = 0;
  for (const ch of String(id)) hash = (hash * 31 + ch.charCodeAt(0)) >>> 0;
  return hash % 360;
};

export const initials = (name) => String(name || '?').replace(/[^A-Za-z0-9 ]/g, '').trim().slice(0, 2).toUpperCase() || '?';

const fallbackStyle = (id) => `background:hsl(${hueOf(id)} 22% 24%);color:hsl(${hueOf(id)} 45% 82%)`;

export const logoOf = (id) => {
  const entry = logos[id];
  return entry && entry.file ? { src: LOGO_DIR + entry.file, bg: entry.bg || '#FFFFFF', scale: entry.scale || 0.7 } : null;
};

export function avatar(id, name, cls = '') {
  const logo = logoOf(id);
  const label = esc(initials(name));
  if (!logo) return `<span class="av ${cls}" style="${fallbackStyle(id)}">${label}</span>`;
  const size = Math.round(logo.scale * 100);
  return `<span class="av logo ${cls}" style="background:${esc(logo.bg)}" data-fallback="${label}" data-hue="${hueOf(id)}">`
    + `<img src="${esc(logo.src)}" alt="" style="width:${size}%;height:${size}%"></span>`;
}

const swapHtml = (img) => {
  const box = img.parentElement;
  if (!box || !box.dataset.fallback) return;
  const hue = box.dataset.hue;
  box.className = box.className.replace('logo', '').trim();
  box.style.cssText = `background:hsl(${hue} 22% 24%);color:hsl(${hue} 45% 82%)`;
  box.textContent = box.dataset.fallback;
};

const swapSvg = (image) => {
  const badge = image.parentNode;
  if (!badge) return;
  const ini = badge.querySelector('.ini');
  const disc = badge.querySelector('.disc');
  if (ini) ini.removeAttribute('display');
  if (disc) disc.setAttribute('fill', disc.dataset.alt);
  image.remove();
};

export function installLogoFallback() {
  document.addEventListener('error', (ev) => {
    const target = ev.target;
    if (target instanceof HTMLImageElement) swapHtml(target);
    else if (target instanceof SVGImageElement) swapSvg(target);
  }, true);
}

export function svgBadge(parent, id, name, x, y, r) {
  const badge = el('g', {}, parent);
  const clipId = 'lc-' + id;
  const clip = el('clipPath', { id: clipId }, badge);
  el('circle', { cx: x, cy: y, r }, clip);
  const logo = logoOf(id);
  const hue = hueOf(id);
  const alt = `hsl(${hue} 22% 24%)`;
  const disc = el('circle', { class: 'disc', cx: x, cy: y, r, fill: logo ? logo.bg : alt, stroke: 'rgba(0,0,0,.35)', 'stroke-width': 1 }, badge);
  disc.dataset.alt = alt;
  const ini = el('text', { class: 'ini', x, y, fill: `hsl(${hue} 45% 82%)` }, badge);
  ini.textContent = initials(name);
  if (logo) {
    ini.setAttribute('display', 'none');
    const w = r * 2 * logo.scale;
    el('image', { href: logo.src, x: x - w / 2, y: y - w / 2, width: w, height: w, preserveAspectRatio: 'xMidYMid meet', 'clip-path': `url(#${clipId})` }, badge);
  }
  return badge;
}
