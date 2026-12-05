import { $, esc, link } from './dom.js';
import { S } from './store.js';
import { XBTN, registerDrawer } from './drawer.js';

const ICON = '<svg width="18" height="18" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3"><path d="M3 2.5h7l3 3v8H3z"/><path d="M5.5 8h5M5.5 10.5h5"/></svg>';

const grouped = () => {
  const docs = new Map();
  for (const item of S.evidence.values()) {
    if (!item.accepted) continue;
    const doc = item.evidence.document;
    if (!docs.has(doc.doc_id)) docs.set(doc.doc_id, { doc, quotes: [] });
    docs.get(doc.doc_id).quotes.push(item.evidence);
  }
  return [...docs.values()];
};

const docHtml = ({ doc, quotes }) => {
  const when = doc.published_at ? ' · ' + esc(doc.published_at) : '';
  const items = quotes.map((e) => `<div class="quote">“${esc(e.claim.quote)}”</div>`).join('');
  return `<div class="docg"><h4>${esc(doc.title)}</h4>`
    + `<div class="src">${esc(doc.publisher)}${when} · ${link(doc.url, 'Open the source')}</div>`
    + `${items}</div>`;
};

function renderSources() {
  const groups = grouped();
  const quotes = groups.reduce((sum, g) => sum + g.quotes.length, 0);
  const summary = groups.length
    ? `${quotes} ${quotes === 1 ? 'quote' : 'quotes'} from ${groups.length} ${groups.length === 1 ? 'document' : 'documents'}`
    : 'Nothing found by research yet';
  $('dh').innerHTML = `<span class="av" style="background:var(--fill2);color:var(--t1)">${ICON}</span>`
    + `<div class="tt"><b>Sources</b><small>${summary}</small></div>${XBTN}`;
  $('db').innerHTML = groups.length
    ? groups.map(docHtml).join('')
    : '<div class="dsec first"><p>Evidence accepted by the research agents appears here, grouped by document.</p></div>';
  return { update: null };
}

registerDrawer('src', renderSources);
