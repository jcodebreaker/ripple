import test from 'node:test';
import assert from 'node:assert/strict';
import { link, safeHref } from '../../web/js/dom.js';

test('only http and https links are kept', () => {
  assert.equal(safeHref('https://example.com/a?b=1'), 'https://example.com/a?b=1');
  assert.equal(safeHref('http://example.com'), 'http://example.com/');
  for (const bad of ['javascript:alert(1)', 'JAVASCRIPT:alert(1)', ' javascript:alert(1)', 'data:text/html,x',
    'vbscript:x', 'file:///etc/passwd', '/relative', '', null, 42]) {
    assert.equal(safeHref(bad), null, String(bad));
  }
});

test('unsafe links render as plain escaped text', () => {
  assert.equal(link('javascript:alert(1)', '<b>Title</b>'), '&lt;b&gt;Title&lt;/b&gt;');
  assert.equal(link('https://example.com/"x', 'T'),
    '<a href="https://example.com/%22x" target="_blank" rel="noopener noreferrer">T</a>');
});
