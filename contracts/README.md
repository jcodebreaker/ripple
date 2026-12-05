# ripple_contracts

The shared contracts every Ripple package builds on: Pydantic models, enums, protocols, settings, errors, hashing and the scenario time grid. It is the only place these are defined, and it imports nothing else from the project. The test fakes that used to live here are in the development-only `testing` package. The models are copied from section 4 of `docs/BUILD_SPEC.md`.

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

## Test

```sh
uv run pytest contracts/tests --cov=ripple_contracts --cov-fail-under=95
```
