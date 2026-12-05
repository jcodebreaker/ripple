const request = async (url, options) => {
  const response = await fetch(url, options);
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const message = body && body.error ? body.error.message : 'Request failed';
    throw Object.assign(new Error(message), { status: response.status });
  }
  return body;
};

const json = (url) => request(url, { headers: { Accept: 'application/json' } });

const post = (url, payload) => request(url, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
  body: JSON.stringify(payload),
});

const part = encodeURIComponent;

export const api = {
  config: () => json('/api/config'),
  runs: (limit = 12) => json('/api/runs?limit=' + limit),
  run: (id) => json('/api/runs/' + part(id)),
  start: (question) => post('/api/runs', { question }),
  fork: (parentRunId, overrides) => post('/api/runs', { parent_run_id: parentRunId, assumption_overrides: overrides }),
  value: (runId, vid, version) => json('/api/runs/' + part(runId) + '/values/' + part(vid) + (version === undefined ? '' : '?version=' + version)),
  evidence: (id) => json('/api/evidence/' + part(id)),
  excerpt: (docId, start, end) => json('/api/documents/' + part(docId) + '/excerpt?start=' + start + '&end=' + end),
  ledger: () => json('/api/ledger?limit=100'),
  logos: () => json('/assets/logos/manifest.json').catch(() => ({})),
  eventsUrl: (id, after) => '/api/runs/' + part(id) + '/events?after=' + after,
};
