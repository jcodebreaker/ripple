# ripple_research

The research layer. It turns a what-if question into a shock, asks the engine for a first simulation, sends agents to find evidence in filings for the scenario's weakest assumptions, verifies every quote in code, merges what survives into a new scenario version, and asks the engine again. The orchestrator owns ordering, budgets, deadlines and every event; models only fill slots.

## Public entry points

- `ripple_research.create_orchestrator(kb, engine, viewer, filings, settings) -> Orchestrator`: the app's composition root finds this by name. `viewer` is the `Viewer` port defined here (`snapshot(spec, result, version, previous)` and `diff(previous_spec, previous, current_spec, current)`); the app passes its `SnapshotViewer`. The engine returns numbers; research asks the viewer to turn them into the snapshot it streams, and builds ledger entries from the engine's numbers in the snapshot's display order. Optional keyword arguments (`clock`, `fixture_root`, `credentials`, `client_factory`) exist for tests.
- `ripple_research.resolve_research_mode(settings) -> ResearchMode`: the one place that turns `auto` into `live` or `offline` (decision P7). The orchestrator uses it too, so `/api/health` and runs always agree.
- Command line: `ripple research "<question>" [--offline] [--jsonl <file>]` in the app, which composes the real packages, and `ripple-dev research ...` on the in-memory knowledge base, fake engine and fake filings. Both print one JSON event per line. Research itself imports only the contracts package.

## Layout

One folder per component, kept in order by import-linter: `run` (orchestrator, round, fork, specs, ledger, setup, mode) > `agents` (agent roles, planner, extraction, analogue checks) | `question` (structurer, offline parser, shock builder) > `slots` (merge, pools, write-back, edge slots) > `verify` (quotes, tie, filing, claims, event rules, sessions) > `state` (run context, documents, event log, query ledger) > `backends` (live, record, replay, pricing, budget, fixtures) | `text` (names, numbers, dates, sentences, grammar, windows) > the root leaves (`clock`, `concurrency`, `prompts`, `roles`, `schemas`, `slotref`, `viewer`) > `errors`. The prompt files stay in `prompts/` at the root.

## Data flow

1. `run.started`; the mode is resolved.
2. The question becomes a `Shock`: the rule-based parser offline, the structurer model live (code still resolves the company and checks any cut size against the question's own percentage).
3. `engine.build_spec`, v0 simulation, `engine.coverage`.
4. Round 1: the planner assigns slots; link researchers, the analogue researcher and the player profiler run concurrently in a task group (a budget stop cancels the others); each lead's document is fetched once through the URL allow-list, cut into windows ranked by counterparty mentions and sent to the extractor; every claim is verified, scored with the shared contracts scorer and merged with the edge's existing evidence; changed edges are written back.
5. v1 simulation and diff against v0's own spec; then a gap round for open slots with `voi >= 0.05`, if budget remains.
6. Coverage refresh, final simulation, diff, ledger entry, `run.done`.

Offline mode replays recorded model outputs from `fixtures/<scenario>/manifest.json` and runs everything else for real against the stored documents in `fixtures/<scenario>/docs/`. A question with no fixture (offline) or no credentials (live) skips research and flags the final snapshot `research_skipped`.

## Fixtures

Two hand-authored fixtures ship, built from real SEC filings fetched during the build:

- `nvda_ceo_departure`: "What if Nvidia's CEO left?"
- `msft_capex_cut`: "What if Microsoft cut data-center spending by 20%?"

Each stored document is the filing's text trimmed to the passages around the quotes (joined by `[...]`), so every quote verifies against what is stored; each document entry also carries the filing metadata (`FilingMeta`) the verifier needs. `RIPPLE_REPLAY_SPEED` scales the authored delays (v1 at about 25 s, final at about 60 s at speed 1). With credentials and `RIPPLE_RECORD_FIXTURE_DIR` set, a live run writes the same format.

## How to test

```
uv run ruff check research
uv run mypy research/ripple_research research/tests
uv run pytest research/tests --cov=ripple_research --cov-fail-under=85
uv run python tools/check_no_comments.py research
```

Tests use no network and no credentials. The live backend is tested against a stub HTTP transport.
