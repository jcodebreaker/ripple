# app decisions

Each entry gives the decision, the options, the choice and the reason.

## Wiring

**D1. How the container reaches the real packages.** Options: import `ripple_data`, `ripple_engine` and `ripple_research` at module level, look up their factories by name at runtime, or import them by name inside the builder. Choice: typed direct imports inside `build_real_container` (and of `resolve_research_mode` inside `resolve_mode`). A missing package raises `ContainerError` naming it. Reason: mypy checks the real signatures (the mypy path includes the three packages), the fakes path never imports them, and the app still starts in fakes mode when they are absent. This replaces the earlier `importlib` plus `getattr` lookup accepted as P7. The fixture orchestrator and the contracts fakes are imported only inside `build_fake_container`.

**D2. Research mode.** An explicit `research_mode` setting wins. Otherwise the container calls `ripple_research.resolve_research_mode(settings)`, because the app may not read `ANTHROPIC_*` itself. If that function is missing, the mode is offline. Accepted as P7.

**D3. Fakes database.** Fakes mode stores runs in `var/ripple_fakes.db`, not `var/ripple.db`, so `make run` never mistakes a fakes session for a built knowledge base. Accepted as P8.

**D4. `uses_fakes` in `/api/config`.** Added beyond the spec's field list so the sidebar footer can say the data is synthetic. Purely additive.

## Runs and streaming

**D5. Sequence numbers.** The run manager re-stamps `seq` as the store's last value plus one. It does not trust the orchestrator's numbering, so the stored log is gapless even if an orchestrator skips numbers.

**D6. Failure without a blind `except`.** An orchestrator exception surfaces through the asyncio task's done-callback, which records `run.error` with code `internal_error`. A stream that ends without a terminal event records `run_incomplete`. At start-up, runs left `running` by a crash get an `interrupted` error.

**D7. Stored payload.** `run_event.payload_json` holds only the event payload. The `RunEvent` envelope is rebuilt from the row's columns on read, so the run ID, sequence number and timestamp are never stored twice.

**D8. SSE.** The handler subscribes before it replays, then drops live events whose `seq` it has already sent, so nothing is lost between replay and live streaming. The heartbeat is `event: ping` with `data: {}` every 15 s (configurable in `create_app` for tests). `Last-Event-ID`, `?after=` and `?version=` must be ASCII digits only (at most 18, at most 2^63 − 1), parsed by one function through a FastAPI dependency, so `+1`, `1_000`, ` 1` and `1 ` are rejected. A bad `?after=` is a 400. A bad `Last-Event-ID` header is ignored and the stream resumes from `after`, or from the start: a browser cannot be told to fix its own header, and a full replay is always correct because the client drops sequence numbers it has seen. Snapshot versions and `?version=` follow the same digit rule and give 400 otherwise.

**D9. Snapshot fallback.** `GET .../snapshots/{v}` reads the knowledge base first, then the matching `sim.snapshot` in the event log. The log query reads only `sim.snapshot` rows, filtered on the snapshot version with `json_extract`, so it never loads the whole log. Fakes mode keeps its knowledge base in memory, so after a restart snapshots still load from the log. The values endpoint needs the stored spec, so after a fakes restart it returns 404, and the UI then says that no provenance is recorded.

## Fixture orchestrator (fakes mode only)

**D10. Why the app has one.** Fakes mode must play a full run (spec 9.1 order) without the research package. `ripple_testing.app.fixture_orchestrator` and its helpers emit the real event types from the shared fakes. They live in the development-only `testing` package and are wired only by `build_fake_container`, which `ripple-dev serve` and the app tests use.

**D11. Hand-set values in the fixture orchestrator.** These are synthetic and exist only to make the demo move:
- `shock:priced_in` by assumption: key person sudden and insider 0.05, sudden and outsider 0.0, planned and insider 0.5, planned and outsider 0.35; spend cut sudden 0.05, guided ahead 0.4. `FixtureEngine`'s hub move depends only on that slot, so this is how the assumption controls change the numbers.
- Spend-cut sizes offered: 10, 20 and 30%, plus the question's own value if different; default magnitude 0.20.
- Research rounds: researched link confidence becomes `1 − (1 − c)(1 − 0.855)`, with `n_eff = 2 + 60c`; the first slot of the first researcher gets one rejected evidence copy and a revised edge (exposure × 1.25); policy blending uses λ = 0.5 against a fixed proposal; the gap round leaves slots with VOI ≥ 0.05 unfilled.
- Ledger entries cover sessions 1, 5 and 21 with model IDs `offline-rules` and `app-fixture`, and use the band's p05 to p95 directly (P9).

**D12. The committed fixture.** `app/tests/fixtures/run_nvda.jsonl` is produced by `ripple-dev record-fixture` with replay speed 0, a stepping clock from 2026-12-04T18:30Z in 250 ms steps, and run ID `run_0000000000a1`. A test regenerates it and compares it with the committed file byte for byte.

## Front end

**D13. Value IDs.** Every figure is rendered through `values.js` with its value ID: `fig` for HTML, `showFig` and `showFigHtml` for a node's own text, and `clearFig` for a non-numeric placeholder (a dash, or "in 2h") that removes the ID. The page ships dashes, not zeros, before a run loads. Following P12, driver shares use `n:{id}:d:{k}`, the player drawer's scenario line uses `sc:{scenario}:hub`, and the noise band uses `n:{id}:t:{q}:{i}`. Further rules:
- An interpolated figure carries the ID of the nearest grid index, or `final` at the horizon.
- A combined figure (market value moved, the hero's market value) carries all its inputs as space-separated IDs, and clicking it shows each input's provenance.
- Counts (companies reached, runs, quotes), clock times and chart axis ticks are not data figures and carry no ID. Axis ticks use `format.tick`, which the provenance check does not treat as a figure formatter.
- Quotes are verbatim source text and are shown as quotes, not as figures.

**D14. Module split.** The spec's module table is kept. `company-drawer.js`, `player-drawer.js` and `sources.js` register themselves with `drawer.js`, which owns only selection, opening and the hooks. `run.js` holds the event handlers so `main.js` stays a boot file. Selection highlighting is done through hooks, which avoids import cycles between the list, the network and the drawer.

**D15. Network layout.** Ring-1 nodes get angular sectors weighted by how many ring-2 descendants they have, so children land next to their parent. Each node owns a box that covers its circle and its two label lines. The box is as wide as the larger of the name and the value line. The name width is estimated per character, calibrated on the label font (14 px, weight 500, 0.04 em tracking) measured in the browser: 11 units per capital, 12.3 for round letters, 14.3 for M, 15.1 for W, 5.4 for I and 5 for a space, plus a 4% margin. "SUPER MICRO" measures 106 and is estimated at 120. The value line is 74 wide ("Reacting…" measures 72.9). Labels stay inside the drawing. Three steps keep boxes apart:
- Circles shrink when the network is crowded: the largest radius is 36 up to 13 nodes and scales with the square root of 13 over the node count beyond that, never below 15.
- Pairwise relaxation pushes overlapping boxes apart along the axis with less overlap. Every move is clamped to the canvas at once, and when the clamp blocks that axis the pair is pushed along the other one. The earlier version clamped after each pass, so nodes against the bottom edge bounced back into each other and the layout never converged (3 to 10 label clashes between 19 and 25 nodes).
- A settling pass places nodes ring by ring; a node that still clashes moves to the nearest free spot on a 4-unit spiral around it.
Tests assert zero box clashes for every synthetic size from 2 to 25 nodes and for 300 seeded random trees of 13 to 25 nodes. With the measured text widths, they also assert no text or circle overlap on 400 random trees of 8 to 15 nodes with real names and on the fixture run. The earlier fixed 68-unit box let real names overlap. A probe of 4 × 3,000 named trees found none, and in the browser the fixture run's rendered text boxes do not intersect.

**D16. Edge style.** An edge is solid once reached when its exposure slot's confidence is at least 0.75 and the edge is not inferred. Before any `slot.status` arrives, the node's own `confidence` stands in for the slot's. A `researching` slot pulses.

**D17. Toasts during replay.** A finished run that is opened streams its whole log at once. Diff toasts show only for runs that were live when opened, so a replay does not flood the screen. Errors always toast.

**D18. Forks keep context.** A forked run keeps the parent's snapshot as the tween source and keeps the parent's research log, evidence and slots. The fork reuses the parent's research (spec 9.1) and emits none of its own.

**D19. Tooling.** eslint 10.16.0 with `@eslint/js` 10.0.1 in flat config (eslint 9 is deprecated), with `max-lines` 300, `max-lines-per-function` 40 and `complexity` 12. A local rule, `ripple/figures-through-values` in `app/lint/figures.js`, runs in `npm run lint` (D21). Front-end tests live in `app/tests/web/` beside the Python tests and run with `node --test` and built-in coverage. There are no runtime npm dependencies.

**D20. Fonts.** System stack only (San Francisco on Mac) with tabular numbers. No web fonts are loaded, and a static test asserts this.

**D21. Provenance check.** Spec 11 says the app renders figures only through `values.js`. Options: a DOM test, or a static check. Choice: a static check, because there is no DOM library in the dev dependencies and a hand-made DOM shim would test the shim. The eslint rule runs on every module except `format.js` and `values.js` and flags:
- any reference to a figure formatter (`pct`, `pctSup`, `usd`, `money`, `cap`, `share`, `band`, `bandSup`) that is not the direct value argument of `fig`, `showFig` or `showFigHtml`. References are resolved through eslint's scopes, so import aliases, namespace members (`F.pct`, `F['pct']`), destructuring, `const p = pct`, `.call`, `.apply` and passing a formatter as a callback are all caught;
- `toFixed`, `toLocaleString`, `toPrecision` and `Intl.NumberFormat`;
- `fig`, `showFig` or `showFigHtml` with a missing, empty or non-string value ID;
- a literal, template or `+` chain that writes a figure: a digit before a unit (`%`, `％`, `&#37;`, `‰`, `×`, `bn`, `bps`, `pp`, `pct`, `percent`, or a capital B, M, K or T), a currency sign (`$`, `€`, `£`, `¥`, `&#36;`) before a digit, a digit before the `.sup` span, or a value next to a unit or currency sign. Adjacent literals are joined first, so `'12' + '%'` counts. CSS functions, hex colours, `style="…"` attributes, a `.style.*` assignment that is the nearest assignment, and the values of CSS keys such as `top` and `width` are exempt.

The check does not depend on the sink, so `textContent`, `innerText`, `innerHTML`, `outerHTML`, `insertAdjacentHTML` and `setAttribute('title' | 'aria-label', …)` are all covered. `tests/web/figures.test.js` runs the rule over every module, checks `index.html`, asserts that every shape in `tests/web/bypasses.js` fails (the reviewer's 28 plus 16 more), and lists allowed shapes. It cannot see a raw number written with no unit (`node.textContent = v`), a figure computed in another module and passed in as a string, or a wrong but non-empty value ID. Those need review. Before the drawer placeholder was fixed, it reported `company-drawer.js:94` (the "0.00%" with no ID) and `:100`, plus untagged figures in `list.js`, `network.js`, `stats.js` and `chart.js`.

**D22. Template trust boundary.** Template text comes from the research package and may hold anything. `renderTemplate` splits the text on `{{value_id}}` tokens, escapes every prose part, then turns back only the exact `<b>` and `</b>` tags. Each token becomes a `fig` span whose ID is attribute-escaped. An unclosed `<b>` can only bold the rest of its own paragraph. Toasts use the template's plain text, read through `DOMParser`, whose documents run no scripts and load nothing.

**D23. Links.** Every external link goes through `dom.link`, which keeps only `http:` and `https:` URLs (parsed with `URL`) and otherwise shows the text without a link. This covers the research log, the sources drawer, the provenance popover and the company drawer's quotes.

**D24. Stale answers in the browser.** Slot values fetched for a template are cached per (run ID, snapshot version); a new version or another run starts an empty cache, and a late answer for an old key is dropped. The drawer also checks its selection token before it writes. `loadRun` and `refreshRuns` each take a sequence token, so only the latest request may change the page. Switching to another run (not a fork) goes through `resetRun`, which notifies `drawer.js`; the drawer then closes and its token moves on, so a late fill cannot land. Value lookups and the slot cache use the run ID and version of the snapshot on screen (`store.origin()`), not `S.run`. During a fork, before the fork's first snapshot arrives, a click therefore asks about the parent's figure that is actually shown.

**D25. Stream retries.** When the event stream drops, the client closes it and asks `GET /api/runs/{id}`:
- a 404 stops for good and shows "This run no longer exists on the server.";
- a finished run that sent nothing new on the last connection stops quietly;
- anything else reconnects from the last sequence number after 1 s, doubling to a 30 s cap, and the delay resets when an event arrives.

The run endpoints report a run that is stored as `running` but has no task in this process as `error`. This happens after a storage failure so total that even marking the run failed did not work. The browser then stops instead of retrying forever.

## Server

**D26. Shutdown.** `RippleServer` subclasses uvicorn's server. On shutdown it first records `run.error` "interrupted" for every live run and closes every open event stream, and only then lets uvicorn wait for connections, with `timeout_graceful_shutdown` 3 s. Tasks that are already done are skipped, so a finished run never gets a second terminal event. Cancelled tasks go into a draining set, and the lifespan's `manager.shutdown()` waits for their clean-up before the store closes. Without this an attached browser kept the stream open and shutdown hung until the heartbeat noticed. Storage errors while recording are logged; the run is then marked failed if possible, and the slot is always freed.

**D27. Local only.** `TrustedHostMiddleware` accepts only `127.0.0.1`, `localhost` and `[::1]` as the `Host`, which blocks DNS rebinding. `ripple serve` binds only to `127.0.0.1`, `localhost` or `::1`, the same list as the trusted hosts without brackets. Any other host exits with code 2.

**D28. Threads and the store lock.** The knowledge base's SQLite connection has no lock and is written in `BEGIN IMMEDIATE` on the event-loop thread. Reading it from a worker thread saw uncommitted rows and could fail with "cannot start a transaction within a transaction". So every handler that touches the knowledge base or the engine is `async`, and so is the services dependency; they all run on the loop thread. A test wraps the knowledge base, records `threading.get_ident()` and whether a loop is running for every call, and asserts one thread. Only the SSE replay reads the run store through `to_thread`. The run store keeps `check_same_thread=False` and its own lock for that one read.

**D29. Small modules.** `runs/clock.py` holds the clock type and `utc_now`; `runs/ids.py` holds run IDs, `spec_version_of` and the digit parser; `runs/events.py` holds `ends_run`, the one rule for a terminal event, shared by the run manager and the SSE stream; the logging module is `log.py`, so it no longer shadows the standard library's name. uvicorn's own loggers are routed through structlog's formatter, so server lines share the app's format. `REPORTS_DIR` and the default fixture path are resolved from the package location, not the working directory.

**D30. Hashes from the contracts.** Spec input hashes use `ripple_contracts.hashing.spec_input_hash`, and the fixture shock's ID is `shock_content_id` over its final content (features, assumptions and priced-in prior included), so a fork with other assumptions gets another ID (P20). The fixture's rejected evidence uses `ripple_contracts.hashing.claim_id(doc_id, span, slot_id, quote)` (P19). Because the value is not part of that key, the rejected misread shares the ID that an accepted claim for the same quote and slot would get. The fixture's accepted evidence comes from the contracts' mini knowledge base with its own IDs, so nothing collides. The committed fixture was regenerated.

**D31. `ripple serve` loads no fakes.** The import rules forbid any runtime package to import `ripple_testing`, and a subprocess test runs `serve` and asserts that no `ripple_testing` module is in `sys.modules`. The container tests stub `ripple_data`, `ripple_engine` and `ripple_research` in `sys.modules`, so they do not depend on those packages' state.

## Requests to bootstrap

None outstanding. P7, P8, P9, P12 and P20 were raised and resolved with the coordinator.

## View (moved from the engine in steps 2 and 3, P48)

`ripple_app.view` composes the engine's `SimResult` into the `Snapshot` contract. These rules moved with it from `engine/DECISIONS.md`.

**V1. A result must belong to its spec.** `compose` (and so `SnapshotViewer.snapshot`) raises `InvalidSpecError` when the result's `spec_hash` is not the spec's `input_hash`, and matches nodes by entity ID, failing on any missing, extra or repeated node.

**V2. `created_at` comes from the spec**, so composing reads no clock and identical inputs give byte-identical JSON. `build_spec` sets the spec's `created_at` to midnight UTC of the shock's `as_of` date; the orchestrator may set either.

**V3. `meta.research_mode` is `OFFLINE` in the composed snapshot.** `SnapshotMeta` requires it, but neither the spec nor the result carries a research mode; the orchestrator sets the real value with `model_copy`. Open since bootstrap: make the field optional in the contract or add it to `ScenarioSpec` (and decide whether it enters the hash).

**V4. Revenue cross-check in the text.** For a spending cut, a first-hop supplier's "why" text names the cut size token next to its revenue share, so readers can see the demand link behind the number.

**V5. Chapters.** Chapter texts emit only `<b>…</b>` around the opening phrase; company and player names inside them are HTML-escaped (`&`, `<`, `>`). The last chapter window ends at 720.01 hours so the final grid point (720) falls inside it.

**V6. Names never become value IDs.** Every company name, player name, action label and slot label put into a template has `{` and `}` replaced by `(` and `)`, so a name such as `X{{n:x:e:p50:final}}` reads as text and adds no reference.

**V7. Flags.** `few_analogues` on the snapshot's meta and `priced_in_conflict` on the hub, named from the engine's two checks.

**V8. Provenance** (DECISIONS P12) resolves every value-ID form, including `n:{id}:d:{k}` (driver share, with that driver only), `sc:{id}:hub` and `n:{id}:t:{q}:{i}` for all five total quantiles. It accepts canonical value IDs only: lowercase, no whitespace, grid and driver indices without leading zeros, known quantiles and fields. A bad grid index, quantile, driver index, field or a slot without a number raises `ValidationFailed`; an unknown company, player share or scenario raises `NotFoundError`. Evidence IDs the knowledge base cannot resolve are skipped. It does not re-hash the spec; it only reads it.

**V9. Diff** (DECISIONS P15–P17) is `diff(previous_spec, previous, current_spec, current)` and stateless. Both specs' hashes are checked first, before the equal-hash shortcut, so a tampered spec carrying an old hash never returns `[]`. Equal hashes return `[]`. Otherwise the engine's `replay` re-simulates the previous spec on the current seed and run count (final effects only), changes are detected on that matched pair with the P14 thresholds, and an item is kept only when the published values moved the same way; `before` and `after` are the published values.

**V10. Diff cause: one deviation from section 8.7 step 5.** The quarter rule compares a slot's contribution with the change measured on the engine's 500-run `attribute` passes (current spec against previous spec, both on the current seed), not with the matched change at the snapshot's run count. Mixing run counts left small rank swaps unnamed when a single slot changed. With like-for-like passes, a single changed slot with unchanged parameters always explains the whole change. A parameter change has no slot and reads "model inputs were updated".

**V11. Diff and snapshot round the same way.** Both use the engine's rounded finals, compute range width as `p90 - p10` with one function and rank on rounded medians; re-simulating a spec on its snapshot's seed and run count gives exactly the published medians, widths and ranks (tested).

**V12. Diff wording follows the measured direction.** For a range item the phrase is "better supported" or "confirmed by new evidence" only when the range narrowed, and "less certain" only when it widened; otherwise it is "revised" (the slot's mean, analogues or policy changed) or "updated". A narrowed range never reads "less certain".
