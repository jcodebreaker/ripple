# ripple_contracts

The shared contracts every Ripple package builds on: Pydantic models, enums, protocols, settings, errors, hashing, the scenario time grid and test fakes. It is the only place these are defined, and it imports nothing else from the project. The models are copied from section 4 of `docs/BUILD_SPEC.md`.

## Public entry points

| Module | What it provides |
|---|---|
| `enums` | Every categorical value used across packages |
| `models` | Immutable models (unknown fields rejected), `CONTRACT_VERSION`, `PIPELINE_VERSION` |
| `protocols` | `KnowledgeBase`, `MarketDataSource`, `FilingSource`, `Engine`, `Orchestrator` |
| `settings` | `Settings`, read from `RIPPLE_*` environment variables and `.env`; empty values fall back to defaults |
| `errors` | `RippleError` and its subclasses; each package derives its own errors from these |
| `hashing` | `canonical_json(model, exclude=...)` and `content_hash(model, exclude)` |
| `grid` | `scenario_grid()`, the fixed 32-point scenario clock |
| `testing` | `InMemoryKB`, `FakeEngine`, `FakeFilingSource`, `make_shock`, `make_spec`, `make_snapshot` |

## Test fakes

- `InMemoryKB()` loads `testing/mini_kb.json`: 13 companies around Nvidia, 16 edges each backed by a synthetic quote in a synthetic document, synthetic market states, six synthetic events per shock class and fitted-style model parameters. Every number in it is invented and the file says so (`"synthetic": true`). Pass a modified `MiniKBData` to build a variant. Writes stay in memory. Edges follow the bitemporal rules of section 5; the ledger follows its hash chain (the hash covers every field except `entry_hash` and `ledger_id`). `ledger_entries` returns the newest first. Evidence for claims added at run time scores `tier × match` with recency 1.
- `FakeEngine` builds specs as section 8.1 describes and returns deterministic, contract-valid snapshots from closed-form numbers: a node's final median is its parent's move times the edge's mean exposure, existence probability and sign; bands widen as confidence falls; nothing moves before a node's onset. It also implements `coverage`, `diff` and `provenance` for every value-ID form.
- `FakeFilingSource(directory, urls=None)` serves the `*.txt` files of a directory, at `https://filings.example.test/<file>` or at the URLs given in `urls`.
- `make_shock`, `make_spec` and `make_snapshot` build ready-made inputs for both shock classes ("What if Nvidia's CEO left?" and "What if Microsoft cut data-center spending by 20%?").

## Test

```sh
uv run pytest contracts/tests --cov=ripple_contracts --cov-fail-under=95
```
