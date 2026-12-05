# ripple_data

Ingestion, the knowledge base and the kill test (BUILD_SPEC sections 5 to 7, work package 12.1).

The package owns the SQLite knowledge base behind the `KnowledgeBase` protocol, the EDGAR client behind `FilingSource`, the only yfinance adapter in the repository, the curated seed graph in `data/seed/`, and the kill test that asks whether exposure-weighted propagation beats sector beta on real hub-move days.

## Entry points

- `ripple_data.open_kb(settings) -> KnowledgeBase`: the `SqliteKB` at `RIPPLE_DB_PATH`, with document text under `RIPPLE_DOCS_DIR`. `add_event` computes event reactions from the prices already stored.
- `ripple_data.open_filing_source(settings) -> FilingSource`: the `EdgarClient` (token bucket at `RIPPLE_SEC_MAX_RPS` on every request and redirect hop, the configured User-Agent, the contract allow-list checked on every hop, a fetch cache in the knowledge base, `Retry-After` or backoff on 429 and 503, hard stop after three 403s). `filing_meta(url)` gives an EDGAR document's form type, document type, registrant, filing date, acceptance time and period of report from the filing index page. A `Retry-After` pauses every caller of the client.
- `ripple_data.sources.yfinance_source.YFinanceSource`: the `MarketDataSource`. It is the only module that imports `yfinance`.
- CLI `ripple-data`:
  - `build [--offline] [--refresh-prices]` loads the seed, downloads prices in one batched request (skipped when cached, forced with `--refresh-prices`, never with `--offline`), writes market state for the 42 companies, the theme volatility and every event's reactions.
  - `verify-seed` checks the committed seed (exit code 1 on any problem).
  - `lock-seed [--init]` appends the hash of each new edge version to the hash chain in `seed/edges.lock.jsonl` and prints the new chain head, which must then be pinned as `LOCK_HEAD` in `ripple_data/seeding/lock.py`; until it is, `verify-seed` fails. It refuses a missing or empty lock unless `--init` starts a new chain. Past versions cannot be edited or removed, and their lock lines cannot be dropped or rewritten, without `verify-seed` failing.
  - `killtest` scores the development set, reads the stored holdout, scores new forward days once into `data/reports/kill_test_forward.json` (version 2.1: frozen 116-day refit, matched placebo, range test, checkpoints at 20 and 40 days), writes `data/reports/kill_test.md` and `.json`, and stores the `kappa_*` and `phi_theme*` parameters fitted on the development set. Forward needs the holdout to be scored first and the forward file to exist; a normal run never creates it.
  - `killtest --holdout` also scores the holdout, once: it reserves `data/reports/kill_test_holdout.json` by exclusive creation and refuses to run again while that file exists.
  - `killtest --freeze-forward` creates `data/reports/kill_test_forward.json` once, after the holdout, with the 116-day refit, range percentiles and bands; it prints the header digest, which must be pinned in `killtest/forward_store.py` before forward days are scored. Forward scoring runs under a lock file beside the store.
  - `stats` prints counts from the knowledge base.
  - `snapshot-seed` (authoring only, uses the network) re-fetches every seed document and rewrites `seed/docs/` and `seed/documents.jsonl`.

## Layout

One folder per component, kept in order by import-linter: `cli` > `build` | `killtest` > `factory` > `sources` > `market` (frames, returns, factors, reactions, state, prices) > `seeding` (including `load`) > `kb` (the SQLite store, schema access, ledger, stats, time format) > the root leaves (`doc_ids`, `errors`, `logs`). `schema.sql` stays at the package root.

## Data flow

1. `seed/` holds the hand-curated inputs: `entities.csv`, `edges.jsonl` (each edge version with its claims, append-only), `edges.lock.jsonl` (hashes of locked versions), `fiscal_year_ends.csv` (periods of report of annual filings, from EDGAR), `documents.jsonl` plus trimmed snapshots in `docs/<sha256>.txt`, `events.jsonl`, `priors.json` and `earnings_days.csv` (hub earnings filing dates from EDGAR, used by one kill-test sensitivity).
2. `seeding/verify.py` checks quotes, numbers and priors; `seeding/load.py` writes entities, documents, claims (spans located in the stored text), edges (fields derived as in section 6.2) and events.
3. `market/prices.py` fetches bars through the `MarketDataSource` into `price_bar` (under `var/`, never committed); `market/factors.py` and `market/returns.py` build log returns, the rolling market model, abnormal returns and the theme factor; `market/state.py` and `market/reactions.py` turn them into `market_state` rows and event reactions.
4. `killtest/` selects hub-move days (`dataset.py`), builds the exposure graph (`graph.py`), fits phi and kappa (`fitting.py`), scores B1, B2, M and B1* (`metrics.py`, `evaluate.py`), runs the placebos (`placebo.py`, `matched.py`), the variants (`blocks.py`) and the forward block (`forward*.py`, `ranges.py`), and writes the reports (`report.py`, `markdown.py`) and parameters (`params.py`). `runner.py` ties it together; `holdout_file.py` guards the one-time holdout. `ripple_testing.data_forward` builds the synthetic forward world the tests use.

## Develop

```
uv run ruff check data && uv run ruff format --check data
uv run mypy data/ripple_data data/tests
uv run pytest data/tests --cov=ripple_data --cov-fail-under=80
uv run python tools/check_no_comments.py data
```

Tests never touch the network: EDGAR responses are recorded or mocked, the yfinance frame under `tests/fixtures/` is synthetic, and the rest runs on synthetic prices and synthetic kill-test worlds. 206 tests, 97% line and branch coverage.

## Live checks (run by hand on 4 December 2026)

`uv run ripple-data build --refresh-prices` completed in about 13 seconds: 221,471 bars for 52 symbols, market state for all 42 companies, reactions for all 32 events. After the fixes the knowledge base was rebuilt with `build --offline` from the seed, reusing those stored bars; `verify-seed` reports `seed ok`. On 5 December the same command appended the 77 corrected `valid_from` versions and the Lumentum fix (238 stored versions: the 237 seed lines plus the superseded pre-fix Lumentum FY2026 version).

`uv run ripple-data stats`:

```
entities: 42
hubs: 7
documents: 85
claims: 198
edge_versions: 238
current_edges: 157
inferred_current_edges: 152
events: 32
events_with_reactions: 32
market_states: 42
price_symbols: 52
price_bars: 221471
model_params: 12
ledger_entries: 0
current_edges_by_type: customer=34, rival=46, supplier=77
current_edges_by_basis: class_prior=143, disclosed=14
events_by_class: customer_spend_cut=14, key_person_departure=18
latest_market_state: as_of=2026-12-03
```

Kill test version 2 (`reports/kill_test.md`; version 1 kept in `reports/kill_test_v1.md`). The holdout was scored once with `killtest --holdout` on 76 hub-move days from 2022-01-13 to 2026-11-09, everything frozen from the development set:

- B2 against B1 (primary): **MARGINAL**. Mean Spearman gain 0.014 (bootstrap P(better) 0.62, 95% interval -0.068 to 0.095), NDCG@10 0.403 against B1's 0.434, placebo p 0.002 (placebo mean gain -0.042, 95th percentile -0.010).
- M against B1 (secondary): **FAIL**. Gain 0.006 (P(better) 0.62, interval -0.032 to 0.046), NDCG@10 0.420 against 0.434, placebo p 0.068 (placebo mean -0.012, 95th percentile 0.008).

On the 40 development days (exploratory, never a verdict) B2 gained 0.055 over B1 (placebo p 0.036) and M 0.005 (placebo p 0.477; KLA's edge now follows the anonymised-customer rule, which moved M slightly from 0.004). The forward set has no days yet; its 116-day refit is frozen in `reports/kill_test_forward.json`.

## Caveats

Prices and market caps come from yfinance, an unofficial source, and are prototype data. Seed documents are SEC filings only. The kill test applies today's edges to past dates on the development and holdout sets; the forward set uses the edges as they were on each day.
