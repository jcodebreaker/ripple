# ripple_contracts

The shared contracts every Ripple package builds on: Pydantic models, enums, protocols, settings, errors, hashing and the scenario time grid. It is the only place these are defined, and it imports nothing else from the project. The test fakes that used to live here are in the development-only `testing` package. The models are copied from section 4 of `docs/BUILD_SPEC.md`.

## Public entry points

| Module | What it provides |
|---|---|
| `enums` | Every categorical value used across packages |
| `models` | Immutable models (unknown fields rejected), `CONTRACT_VERSION`, `PIPELINE_VERSION` |
| `dists` | The `Dist` union, discriminated on `kind`, with one typed parameter model per kind; the JSON is unchanged |
| `refs` | `EdgeId` and `SlotRef`, the one definition of edge IDs and slot IDs: typed refs that check themselves when built, their text form and the parsers |
| `value_refs` | `ValueRef`, the one definition of value IDs, on the same grammar |
| `results` | `SimResult`, with `Contribution` as a union tagged by `source` |
| `protocols` | `KnowledgeBase`, `MarketDataSource`, `FilingSource`, `Engine`, `Orchestrator` |
| `settings` | `Settings`, read from `RIPPLE_*` environment variables and `.env`; empty values fall back to defaults |
| `errors` | `RippleError` and its subclasses; each package derives its own errors from these |
| `hashing` | `canonical_json(model, exclude=...)` and `content_hash(model, exclude)` |
| `grid` | `scenario_grid()`, the fixed 32-point scenario clock |

The modules stay flat; import-linter keeps their order: `protocols` > `evidence` | `grid` | `results` | `value_refs` > `models` > `dists` | `refs` > `enums` > `errors` | `hashing` | `settings`.

## Test

```sh
uv run pytest contracts/tests --cov=ripple_contracts --cov-fail-under=95
```
