export const NS = 'http://www.w3.org/2000/svg';

export const $ = (id) => document.getElementById(id);

export const el = (tag, attrs, parent) => {
  const node = document.createElementNS(NS, tag);
  for (const k in attrs) node.setAttribute(k, attrs[k]);
  if (parent) parent.appendChild(node);
  return node;
};

export const h = (html) => {
  const t = document.createElement('template');
  t.innerHTML = html.trim();
  return t.content.firstElementChild;
};

const cache = new WeakMap();

export const setT = (node, s) => {
  if (cache.get(node) !== s) { node.textContent = s; cache.set(node, s); }
};

export const setH = (node, s) => {
  if (cache.get(node) !== s) { node.innerHTML = s; cache.set(node, s); }
};

export const resetH = (node, s) => {
  if (node.innerHTML !== s) node.innerHTML = s;
  cache.set(node, s);
};

export const setVid = (node, vid) => {
  if (node.dataset.vid !== vid) node.dataset.vid = vid;
};

export const esc = (s) => String(s ?? '')
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  .replace(/"/g, '&quot;').replace(/'/g, '&#39;');

const SAFE_SCHEMES = new Set(['http:', 'https:']);

export const safeHref = (url) => {
  if (typeof url !== 'string' || !URL.canParse(url)) return null;
  const parsed = new URL(url);
  return SAFE_SCHEMES.has(parsed.protocol) ? parsed.href : null;
};

export const link = (url, text) => {
  const href = safeHref(url);
  if (!href) return esc(text);
  return `<a href="${esc(href)}" target="_blank" rel="noopener noreferrer">${esc(text)}</a>`;
};
