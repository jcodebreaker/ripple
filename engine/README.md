# ripple_engine

The simulation engine (BUILD_SPEC section 8, work package 12.2). It turns a `ScenarioSpec` into a `SimResult` (`ripple_contracts.results`): Monte Carlo quantiles of how a shock at one company spreads through its suppliers, customers and rivals over 30 days. It returns numbers only; every label, sentence, chapter, ranking, diff explanation and provenance lookup is built by the app's view (`ripple_app.view`).

The engine is a pure, deterministic function of the spec and holds no state between calls. It is seeded from the spec hash, vectorised in NumPy, makes no LLM or network calls and reads no clock while simulating. Published numbers are rounded to 6 decimals (`quantiles.rounded`, `round_one`); the per-node breakdown (`Contribution`, one tagged term per theme, analogues, link or player) is left unrounded so the view's shares match the old output exactly.

## Entry points

- `ripple_engine.create_engine() -> MonteCarloEngine`, which implements the `Engine` protocol in `ripple_contracts.protocols`:
  - `build_spec(shock, kb, run_id)` reads the knowledge base and freezes everything the simulation needs, including every parameter, so an old spec replays the same after priors change.
  - `coverage(spec)` scores each slot's value of information (shock slots against the whole picture, edge and player slots given the shock) and opens the uncertain ones.
  - `simulate(spec, stage, n_runs) -> SimResult`: the engine version (`ripple_engine.version.ENGINE_VERSION`, carried only on the result); per node (in spec order) the effect and total quantile series, the usual 80% range, sigma units, the chance of a fall, the priced-in conflict check and the breakdown by channel and link; the player's action shares and the per-action medians as ordered pairs; the few-analogues check; the seed. It rejects a spec whose `input_hash` does not match its content, a spec missing a parameter it reads or a slot ID that does not parse, its `shock:priced_in` slot or its player's policy slot, and a player whose members are empty, repeated, outside the spec or include the shocked company.
- `ripple_engine.diffing.replay(spec, seed, n_runs)` and `attribute(previous_spec, current_spec, seed, slot_ids)` are the numeric half of a diff: final p10, p50 and p90 per node for a spec on given random numbers, and the same with each changed slot put back one at a time. The app decides what changed and words it.
- CLI `ripple-engine`:
  - `ripple-engine simulate --spec spec.json --stage final --runs 10000 --out result.json` writes the `SimResult` (`--runs` defaults to `Settings().final_runs`).

## Data flow

1. `spec_builder` takes the 2-hop neighbourhood of the shocked company, keeps the companies that have a market state, finds each one's best route (`routes`), and writes one slot per uncertain input (`slots`, `players`). Fitted parameters from the knowledge base are shrunk towards the priors in `priors`.
2. `model` compiles the spec into arrays (`layout`): node order, edge index arrays, onsets and volatilities. `parameters.resolve` reads the parameter names once and returns typed handles grouped by kernel (network, reaction, timing, responses, recalibration); truncation and clipping are properties of a handle, not of its name.
3. `sampling` draws every slot and parameter with Latin hypercube uniforms and inverse CDFs (`dists`, over the typed `Dist` union in `ripple_contracts.dists`), each from its own named sub-stream. `redraw` and `fix_slot` take a typed `SlotRef` from `ripple_contracts.refs`.
4. `simulation` combines the hub's reaction (`base_reaction`), the theme channel (`theme`), the graph channel (`graph`) and the player's response (`actions`, `players`).
5. `paths` spreads the effects over the time grid (`timing`) and adds everyday noise; `quantiles` summarises them.
6. `result` assembles the `SimResult` with `drivers` (the mean-input breakdown by channel and link) and `scenarios` (action shares and per-action medians).
7. `coverage` and `diffing` work on top of the same model.

## Develop

From the repository root:

```
uv run ruff format engine && uv run ruff check engine
uv run mypy engine/ripple_engine engine/tests
uv run pytest engine/tests --cov=ripple_engine --cov-fail-under=90
uv run python tools/check_no_comments.py
```

`ripple_testing` holds one committed spec per shock class (`spec_key_person_nvda.json`, `spec_spend_cut_msft.json`, loaded by `ripple_testing.specs.load_spec`), built from the in-memory knowledge base with `run_id run_000000000001`. `test_spec_builder` checks that rebuilding them gives the same JSON; regenerate them with `ripple-dev build-spec --question-class key_person_departure --target nvda --out spec.json` (`--magnitude 0.2` for a spending cut; `--run-id` to pin the run ID), which builds on the in-memory knowledge base, if the builder changes on purpose. `tests/goldens/` pins, for both fixtures, the full snapshot the app composes from `simulate`, `coverage`, one fork's diff, 20 provenance lookups and the mean-input outcome (see the root README); the snapshot, diff and provenance parts now go through `ripple_app.view`, so a wording change fails them from the app side. `ripple_testing.engine` holds the synthetic graphs (a 42-node wide graph for the performance budgets, a 3-node chain for hop decay) and the raw-simulation helper used by the property tests.

Design choices and every prior with its rationale are in `DECISIONS.md`.
