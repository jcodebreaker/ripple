# ripple_app: API server and web UI

`ripple_app` serves the Ripple web page and the JSON and server-sent-event API behind it. It turns a what-if question into a run. A run is driven by the research orchestrator, which streams events that are stored, replayed and resumed. The page renders those events: there is no hard-coded data in the front end.

## Public entry points

- `ripple serve` starts uvicorn on `RIPPLE_HOST:RIPPLE_PORT` (default `127.0.0.1:8787`). It binds only to `127.0.0.1`, `localhost` or `::1`, accepts only `127.0.0.1`, `localhost` and `[::1]` in the `Host` header, and on Ctrl-C marks live runs interrupted and closes open streams before waiting at most 3 s. The same server on the synthetic fakes and the fixture orchestrator, with no database and no network, is `ripple-dev serve` from the development-only `testing` package.
- `ripple research "<question>" [--offline] [--jsonl <file>]` runs one question through the real research orchestrator, knowledge base and engine, and prints one JSON event per line.
- `ripple_app.api.app.create_app(settings=None, build=build_real_container, heartbeat_s=15.0) -> FastAPI` builds the app for tests or embedding; tests pass `ripple_testing.app.container.build_fake_container`.
- `ripple_app.container.build_real_container(settings) -> Container` wires the knowledge base, filing source and orchestrator, handing research the engine and the app's `SnapshotViewer`.
- `ripple_app.view` is the presentation layer the engine used to hold. `snapshot.compose(spec, result, version, previous)` turns the engine's `SimResult` into the `Snapshot` contract: names, labels, the usual-range label, driver labels and shares, confidence, ranks, why and watch sentences (`texts`), timeline, chapters and meta (`story`), the player's histogram, moves and scenario labels (`players`). `diff.diff` decides which medians, ranges and ranks changed enough to report and words the cause, using the engine's `replay` and `attribute`. `provenance.provenance` parses a value ID once into a typed `ValueRef` (`ripple_contracts.value_refs`) and resolves it to its slots, parameters and evidence; `value_ids.token` writes a `ValueRef` into text. `viewer.SnapshotViewer` implements research's `Viewer` port with these.

## Layout

One folder per component, kept in order by import-linter: `cli` > `api` (the FastAPI app, request models, dependencies, SSE, server, routes) > `container` > `runs` (run manager, run store, terminal-event rule, IDs, clock) | `view` > the root leaves (`errors`, `log`). The web root is `app/web`, two levels above `api/app.py`.

## Endpoints

| Method and path | Returns |
|---|---|
| `GET /api/health` | Status, resolved research mode, versions, entity and edge counts, prices as-of |
| `GET /api/config` | UI bootstrap: mode, example questions, universe size, volatility and price sources, kill-test verdict, `uses_fakes` |
| `GET /api/killtest` | `data/reports/kill_test.json`, or 404 |
| `GET /api/entities`, `GET /api/entities/{id}` | Entities; one entity with market state, edges and evidence |
| `GET /api/evidence/{id}` | One evidence record |
| `GET /api/documents/{doc_id}/excerpt?start&end` | The quoted span with about 400 characters of context on each side |
| `GET /api/ledger?limit` | Ledger entries and the chain check |
| `POST /api/runs` | 202 with `{run_id}`; body `{question}` or `{parent_run_id, assumption_overrides}`; 429 past two active runs |
| `GET /api/runs?limit`, `GET /api/runs/{id}` | Run summaries; a run stored as running with no live task is reported as `error` |
| `GET /api/runs/{id}/events?after=` | Server-sent events, resumable with `Last-Event-ID` or `after` (ASCII digits only, so `+1`, `1_000` and padded values are rejected; a bad `after` is 400, a bad header replays from `after` or the start); 15 s heartbeat; closes after `run.done` or a non-recoverable `run.error` |
| `GET /api/runs/{id}/snapshots/{version or latest}` | A snapshot from the knowledge base, falling back to the logged `sim.snapshot` of that version; 400 for a version that is not digits |
| `GET /api/runs/{id}/values/{value_id}?version=` | Provenance of one figure; `version` is digits only |
| `GET /` and static files | The web UI from `app/web/` |

Errors are always `{"error": {"code", "message"}}`.

## Run and test

```
uv run ripple-dev serve                # synthetic data, no keys, no network
uv run ripple serve                    # real packages and var/ripple.db
uv run pytest app/tests --cov=ripple_app --cov-fail-under=80
uv run ruff check app && uv run mypy app/ripple_app app/tests
uv run python tools/check_no_comments.py app
cd app && npm ci && npm run lint && npm test
```

`npm test` runs `node --test` over the pure front-end modules (time, format, interpolate, value IDs, SSE parsing and retries, network layout, slot cache, link checks) with an 80% line-coverage floor. It also runs the provenance check (`tests/web/figures.test.js`), and `npm run lint` applies the same rule from `app/lint/figures.js`.

## Data flow

1. `POST /api/runs` makes the run manager store a `RunSummary` and start a task that consumes `orchestrator.run(request)`.
2. Each `RunEvent` gets the next sequence number, is appended to SQLite (`run_event`), updates the run row (title, stage, run count, status) and goes to every live subscriber.
3. `GET .../events` subscribes first, replays stored events after the resume point, then forwards live ones with de-duplication by sequence number.
4. The browser opens one `EventSource` per run. Its handlers fill a single state object, and each `sim.snapshot` rebuilds the components while the playhead, selection and play state are kept. Every figure is computed from the snapshot by interpolation, multiplication by a market value, or a sum, and is rendered with its value ID in `data-vid`.
5. Clicking a figure in a drawer calls the values endpoint, which resolves that figure's provenance in `ripple_app.view.provenance`. The quote can be expanded through the evidence and excerpt endpoints.

## Front end

`app/web/index.html` is the reference markup with no inline scripts or handlers. The styles in `app/web/styles/` are the reference CSS split by area; fonts are the system stack only. The modules in `app/web/js/` each stay under 300 lines and follow the module table of spec 10.2, plus `company-drawer.js`, `player-drawer.js`, `sources.js` and `run.js`, which keep `drawer.js` and `main.js` small. Logos come from `app/web/assets/logos/manifest.json`, which this package reads but never writes; initials on a hue from the entity ID are the fallback.

## Browser check (2026-12-04, fakes, 1440 × 900)

Done by hand in the desktop app's browser against the fakes (then `ripple serve --fakes`, now `ripple-dev serve`), with `docs/ui-reference.html` open next to it. Screenshots are in `app/docs/`:

| File | What it shows |
|---|---|
| `01-live-run-snapshot-arrives.jpg` | A live run: a new snapshot arrives mid-playback, the playhead holds, the first diff cause is shown as a toast |
| `02-overview.jpg` | Header, assumptions, stats, hero chart, Most affected (finished run) |
| `03-network-and-players.jpg` | Network with logo badges, travelling dots, label-aware layout; Who is deciding |
| `04-timeline-and-research-log.jpg`, `05-research-log.jpg` | Timeline with the current row; research log with agent, evidence, link and update rows |
| `06-company-drawer-provenance.jpg` | Company drawer; clicking the day-30 median shows its driver, quote and source link |
| `07-player-drawer.jpg` | Player drawer: choices with scenario lines, moves, closing note |
| `08-assumption-fork.jpg` | Changing "CEO leaves" to "As planned": forked run, playhead kept, "Re-ran 10,000 simulations · As planned, Insider" |
| `09-sources-drawer.jpg` | All accepted evidence grouped by document |
| `10-track-record.jpg` | Ledger with chain status and the kill-test line |
| `11-unsupported-question.jpg` | Unsupported question: error toast and empty states |
| `ref-01-overview.jpg`, `ref-02-network.jpg` | The reference at the same size, for comparison |

Checked: play, pause, scrubbing, speed (1×, 2×, 0.5×), restart, arrow keys between events, space, Escape, ⌘K, list and node selection, both drawers, the sources drawer, the assumption fork, "Show all", "Not in this build" toasts, the provenance click with the expanded passage, and an audit that every percentage and dollar figure in the simulation view sits inside a `data-vid` element. The only exceptions are chart axis ticks and verbatim quotes from sources. No console errors.
