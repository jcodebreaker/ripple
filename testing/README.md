# ripple_testing

Development only. It holds every fake, fixture builder and test helper that used to sit inside the runtime packages, the fake-mode commands and the golden harness. The runtime packages never import it (`make lint-imports` enforces this), and it is installed only with the development tools.

## Fakes

- `InMemoryKB()` loads `mini_kb.json`: 13 companies around Nvidia, 16 edges each backed by a synthetic quote in a synthetic document, synthetic market states, six synthetic events per shock class and fitted-style model parameters. Every number in it is invented and the file says so (`"synthetic": true`). Pass a modified `MiniKBData` to build a variant. Writes stay in memory. Edges follow the bitemporal rules of section 5; the ledger follows its hash chain (the hash covers every field except `entry_hash` and `ledger_id`). `ledger_entries` returns the newest first. Evidence for claims added at run time scores `tier × match` with recency 1.
- `FakeFilingSource(directory, urls=None)` serves the `*.txt` files of a directory, at `https://filings.example.test/<file>` or at the URLs given in `urls`.
- `make_shock`, `make_spec` and `make_snapshot` build ready-made inputs for both shock classes ("What if Nvidia's CEO left?" and "What if Microsoft cut data-center spending by 20%?") with the real engine; `make_snapshot` composes the engine's result through the app's view. `specs.load_spec` reads the two committed specs.
- Tests use the real engine with the app's `SnapshotViewer`; there is no fake engine for the `Engine` protocol.

## Helpers by package

- `engine`: synthetic graphs (wide, chain and generated), `set_slot`, `beta`, `point` and the raw-simulation helper.
- `research`: the research knowledge base, `FakeClock`, `Runner`, `RecordingViewer` (records which spec pairs were diffed) and offline-run helpers.
- `data`, `data_forward`, `data_http`, `data_seed`: the mini knowledge base loader, synthetic prices, the synthetic forward world, a stub EDGAR transport and seed-file editors.
- `app`: the fixture orchestrator, its closed-form `FixtureEngine` (it still returns a finished snapshot, so the committed `run_nvda.jsonl` stays byte-identical; both go in step 9), its helpers, and `build_fake_container`.

## Commands

- `ripple-dev serve`: the app on the fakes, with no database and no network.
- `ripple-dev record-fixture [--out PATH]`: regenerates `app/tests/fixtures/run_nvda.jsonl`.
- `ripple-dev research "<question>" [--offline] [--jsonl <file>]`: the real research orchestrator on the fakes.
- `ripple-dev build-spec --question-class ... --target ... --out ...`: a scenario spec from the in-memory knowledge base, as committed in `ripple_testing/spec_*.json`.
- `ripple-dev freeze-golden-db`: copies `var/ripple.db` to `var/goldens/ripple.db`, the frozen copy the kill-test goldens read. `make golden-update` runs it first.

## Goldens

`goldens.core` writes outputs in a stable, diff-friendly form and compares them: strings, integers, booleans and missing values exactly, floats within 1e-12 of the larger magnitude with an absolute floor of 1e-15. The relative bound absorbs last-bit differences between numpy and libm builds (macOS arm64 against Linux x86 CI); the floor only matters for values that should be zero, where a relative bound would demand bit equality. Nothing is blanked: timestamps come from the spec or `FakeClock` and run IDs are fixed, so every string is deterministic, and labels and texts are pinned too.

`goldens.engine` and `goldens.research` produce the committed engine and offline-research goldens; the engine set covers every stage at 2,000 and 10,000 runs (the engine's result composed by `ripple_app.view.snapshot.compose`), mean mode, coverage, a fork (diffed by `SnapshotViewer`), provenance (`ripple_app.view.provenance`), and variants that hit the few-analogues fallback, the minimum analogue count and both ends of the spend-cut scaling clip. `goldens.killtest` and `goldens.killtest_report` compute, from a copy of the frozen `var/goldens/ripple.db`, the per-day predictions of every arm and variant and the development-block report (rules, metrics, placebo, bootstrap, verdicts, fitted parameters, the forward block and its random and matched placebo permutations). Only SHA-256 digests are committed, with the frozen copy's own digest; a test refuses to run against a different copy. The full outputs stay in `var/goldens/killtest.json` for diffs. `goldens.holdout_graph` applies `data/reports/kill_test_holdout_graph.json` to a copy and reproduces the sealed holdout (P47).

## Test

```sh
uv run pytest testing/tests
```
