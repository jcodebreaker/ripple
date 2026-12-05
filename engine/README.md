# ripple_engine

The simulation engine (BUILD_SPEC section 8, work package 12.2). It turns a `ScenarioSpec` into a `Snapshot`: Monte Carlo paths of how a shock at one company spreads through its suppliers, customers and rivals over 30 days.

The engine is a pure, deterministic function of the spec and holds no state between calls. It is seeded from the spec hash, vectorised in NumPy, makes no LLM or network calls and reads no clock while simulating. Every number it shows carries a value ID that `provenance` resolves to its slots, parameters and evidence. Every text is a template of names and value-ID tokens, never typed figures.

## Entry points

- `ripple_engine.create_engine() -> MonteCarloEngine`, which implements the `Engine` protocol in `ripple_contracts.protocols`:
  - `build_spec(shock, kb, run_id)` reads the knowledge base and freezes everything the simulation needs, including every parameter, so an old spec replays the same after priors change.
  - `coverage(spec)` scores each slot's value of information (shock slots against the whole picture, edge and player slots given the shock) and opens the uncertain ones.
  - `simulate(spec, stage, version, n_runs, previous=None)` returns a `Snapshot`. It rejects a spec whose `input_hash` does not match its content, a spec missing any parameter, its `shock:priced_in` slot or its player's policy slot, and a player whose members are empty, repeated, outside the spec or include the shocked company.
  - `diff(previous_spec, previous, current_spec, current)` explains what the change of inputs did: it re-simulates the previous spec on the current snapshot's random numbers, so it never reports Monte Carlo noise, and names the changed slot by putting each one back. It holds no state: any engine instance gives the same answer. Each snapshot must come with the spec it was simulated from, and both specs' hashes are checked before anything else.
  - `provenance(spec, snapshot, value_id, kb)` explains one number.
- CLI `ripple-engine`:
  - `ripple-engine simulate --spec spec.json --stage final --runs 10000 --out snapshot.json` (`--runs` defaults to `Settings().final_runs`).

## Data flow

1. `spec_builder` takes the 2-hop neighbourhood of the shocked company, keeps the companies that have a market state, finds each one's best route (`routes`), and writes one slot per uncertain input (`slots`, `players`). Fitted parameters from the knowledge base are shrunk towards the priors in `priors`.
2. `model` compiles the spec into arrays (`layout`): node order, edge index arrays, onsets and volatilities.
3. `sampling` draws every slot and parameter with Latin hypercube uniforms and inverse CDFs (`dists`), each from its own named sub-stream.
4. `simulation` combines the hub's reaction (`base_reaction`), the theme channel (`theme`), the graph channel (`graph`) and the player's response (`actions`, `players`).
5. `paths` spreads the effects over the time grid (`timing`) and adds everyday noise; `quantiles` summarises them.
6. `snapshot` assembles the result with `drivers`, `texts`, `story` (timeline and chapters) and `scenarios`.
7. `coverage`, `diffing` and `provenance` work on top of the same model.

## Develop

From the repository root:

```
uv run ruff format engine && uv run ruff check engine
uv run mypy engine/ripple_engine engine/tests
uv run pytest engine/tests --cov=ripple_engine --cov-fail-under=90
uv run python tools/check_no_comments.py
```

`engine/tests/fixtures/` holds one committed spec per shock class, built from the in-memory knowledge base with `run_id run_000000000001`. `test_spec_builder` checks that rebuilding them gives the same JSON; regenerate them with `ripple-dev build-spec --question-class key_person_departure --target nvda --out spec.json` (`--magnitude 0.2` for a spending cut; `--run-id` to pin the run ID), which builds on the in-memory knowledge base, if the builder changes on purpose. `tests/goldens/` pins every number of `simulate`, `coverage`, one fork's `diff`, 20 provenance lookups and the mean-input outcome for both fixtures (see the root README). `ripple_testing.engine` holds the synthetic graphs (a 42-node wide graph for the performance budgets, a 3-node chain for hop decay) and the raw-simulation helper used by the property tests.

Design choices and every prior with its rationale are in `DECISIONS.md`.
