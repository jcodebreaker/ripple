# Engine decisions

Choices made inside `engine/` where BUILD_SPEC section 8 leaves room, plus every prior with its rationale (section 8.8). Each prior is shipped as a `ModelParam` with `source = prior` and a note starting "Assumed, not fitted.", so the UI's provenance shows it as assumed.

## Priors

| Name | Prior | Rationale |
|---|---|---|
| `kappa_supplier` | normal(0.8, 0.5), truncated at 0 | A supplier's share price follows a hub move most closely: lost orders hit its revenue directly. Below 1 because exposure already scales the move. Wide because pass-through varies by contract and pricing power. Shrunk towards the knowledge base's fitted value when there is one. |
| `kappa_customer` | normal(0.4, 0.4), truncated at 0 | A customer feels supply risk less than a supplier feels lost demand: it can usually re-source or absorb cost. About half the supplier pass-through. |
| `kappa_rival` | normal(0.3, 0.4), truncated at 0 | Rivals move least, and their direction is uncertain (they can gain share or fall with the sector), so the size is small and the sign comes from the edge's sign slot. |
| `phi_theme_pooled` | normal(0.3, 0.2) | How much of a hub move the whole AI-chip trade repeats. Pooled across hubs; a hub's own `phi_theme:{hub}` is shrunk towards this pooled posterior. |
| `exposure_alpha` | point 0.5 | Concave response to exposure (`e^0.5`): a 4% customer matters more than a quarter of a 16% one, because small exposures are often under-reported and markets react to the headline link. |
| `delta_hop` | normal(0.5, 0.1) | Each extra hop halves the effect: second-order links are diluted by other customers and by time. |
| `kappa_rev` | lognormal(median 1.5, sigma 0.5) | A 1% revenue loss moves the share price by more than 1% because margins are operating-levered; positive by construction. |
| `class_return_multiplier:key_person_departure` | point 0.5 | A leader leaving changes sentiment more than orders: half the hub move passes through the graph, the rest through the theme channel. |
| `class_return_multiplier:customer_spend_cut` | point 0.0 | A buyer's own share-price reaction is not what reaches its suppliers; they lose its spending, which the demand formula carries. |
| `m_ref` | point 0.20 | The reference cut size the analogue spending cuts roughly match; reaction sizes scale by `m / m_ref`, clipped to [0.25, 3]. Also the assumed size when a question gives none. |
| `kernel_gamma` | point 1.0 | Analogue similarity kernel `exp(-gamma × mismatched features)`: each mismatched feature cuts an event's weight to about 37% of a perfect match, so close analogues dominate without silencing the rest. |
| `shrink_kappa0` | point 5.0 | Prior weight of the class-wide mean when fitting the analogue reaction: five pseudo-events, so six real analogues move the estimate a little over half way. |
| `tau_immediate_h` | lognormal(median 0.75, sigma 0.3) | Names trading when the news lands reprice within the first hour. |
| `k_immediate` | point 1.0 | Exponential arrival: fastest at the start. |
| `tau_next_session_h` | lognormal(median 1.5, sigma 0.3) | Names that wait for their next session reprice quickly once it opens. |
| `k_next_session` | point 1.0 | Exponential arrival, as above. |
| `tau_drift_h` | lognormal(median 72, sigma 0.3) | Drifting names and player responses take about three days to show. |
| `k_drift` | point 1.2 | Slightly S-shaped: a drift starts slowly then builds. |
| `lambda_policy` | point 0.5 | Equal weight to a researched policy and the base rate until there is a track record. |
| Base-rate policy table | mild (0.85, 0.10, 0.05), moderate (0.70, 0.20, 0.10), severe (0.50, 0.30, 0.20) | Orders are committed quarters ahead, so holding dominates; second sourcing becomes likely only when the disruption looks long. Rows store a one-line rationale and "Base rate" as precedent. |
| `action_trim_cut` | point 0.10 | A trim is a tenth of the relevant purchases or spending: large enough to show, small next to a full cancellation. |
| `action_counter_raise` | point 0.05 | Stepping in to raise spending is rarer and smaller than cutting. |
| `recalibration` | point 1.0 | Noise multiplier on everyday volatility; neutral until the ledger fits it in Phase 2. |
| `shock:priced_in` | Beta(mean = shock prior, n_eff 10), default mean 0.05 | Most shocks are news; research can tighten it. `build_spec` always writes the slot; `compile_model` rejects a spec without it. |
| Analogue fallback | Student-t(0, 1.5, df 2.5) per window when fewer than 3 analogues | With too few events the hub reaction falls back to a wide, fat-tailed z; the snapshot carries the `few_analogues` flag. |

**Replay.** A spec carries every parameter it needs: `build_spec` writes all the priors above (overlaid with fitted values) into `ScenarioSpec.params`, and `compile_model` rejects a spec that lacks any prior name with `InvalidSpecError`. Nothing is filled from the current priors at simulation time, so changing a prior later never changes the numbers of an old spec (tested by replaying a fixture after patching a prior). The same holds for slots: a spec with a player but no policy slot (or a policy slot without a table), or with no `shock:priced_in` slot, is rejected rather than filled from today's base-rate table or prior; the policy table used is always the spec's own, blended with the spec's `lambda_policy` when it was built. The alternative, a priors version in the spec and the hash, was not chosen because it still needs the old prior table to be kept around.

The fitted parameters (`kappa_*`, `phi_theme:*`, `phi_theme_pooled`, `theme_vol_daily`) come from the knowledge base; `kappa_*` and `phi_theme_pooled` are combined with the priors above by precision weighting (normal-normal), and `phi_theme:{hub}` is combined with the pooled posterior. `theme_vol_daily` has no prior and is required.

## Sampling and determinism

- **Seed.** `int(sha256(f"{input_hash}:{stage}:{n_runs}")[:15], 16)`, the same as `FixtureEngine`'s `simulation_seed` in `ripple_testing.app.fixture_engine`. Coverage uses the same function with stage `coverage` and its 500 runs.
- **Named sub-streams instead of positional `spawn()`.** Each slot, parameter and noise series draws from `SeedSequence(seed, spawn_key=(sha256(name)[:16],))`. Section 8.9 asks for `spawn(...)` in a fixed order so that adding a draw does not reorder others; keying by name gives that guarantee without a global order, and gives common random numbers across specs: two specs simulated on the same seed and run count get identical draws for every slot and parameter they share unchanged. `coverage`, `diff` (its matched baseline and its revert passes, which redraw only the reverted slot) and the property tests rely on this.
- **Latin hypercube uniforms and inverse CDFs** for every distribution, which cuts Monte Carlo noise at 2,000 runs. The beta inverse CDF is tabulated once per (mean, n_eff) on a 1,025-point grid with `scipy.special.betaincinv` and interpolated; degenerate means (0 or 1) return the mean.
- **Kappas are truncated at 0** with a proper truncated normal, so pass-through never flips sign; direction comes only from the hub move and the rival sign slot.
- **`delta_hop` is clipped to [0.1, 0.9]** so a tail draw cannot amplify or kill propagation.
- **`input_hash` is verified.** `simulate` and `coverage` recompute `spec_input_hash(spec)` from `ripple_contracts.hashing` and raise `InvalidSpecError` on a mismatch. Shock IDs are taken as given (`shock_content_id` is the caller's). The app's diff checks both specs the same way before anything else.
- **Summaries run in 4 threads**, one block of nodes each; every block draws from its own named streams, so the result does not depend on scheduling. `coverage` scores its slots in 4 threads for the same reason.

## Model

- **Effects are exactly 0 up to each node's onset**, including the drift ramp and the player ramp, so the "nothing before onset" property is exact rather than approximate.
- **Runs with no primary shock hold.** If a run's primary shock is zero (zero magnitude, or fully priced in), the player is forced to `hold`, so a zero shock gives zero effect everywhere.
- **Zero magnitude means zero scale.** `magnitude_scale` returns 0 for a zero cut instead of clipping it up to 0.25.
- **Missing magnitude.** A spending cut with no stated size uses `m_ref` with confidence 0.3 and the label "Size of the spending cut (assumed)". `compile_model` rejects a spending cut with neither slot nor stated magnitude.
- **Companies without a market state are dropped** from the spec (the hub is required: `NotFoundError`). `market_state` is retried per company when the batch call fails.
- **Player members must be spec nodes.** `build_spec` picks members among the spec's companies, and `compile_model` rejects a player whose `member_ids` name a company outside the spec, with an `InvalidSpecError` that lists them. It also rejects an empty member list, a repeated member and the shocked company as a member: the player is the shocked company's counterparties, and a repeat would count one member's impulse twice. Members outside the spec have no edges in the spec, so their impulse could not be computed; silently dropping them would change the player without saying so.
- **Policy fixed at its mean** (for VOI and drivers) uses the expected action weights per bucket rather than one sampled action.

## Outputs

- **Totals** (DECISIONS P9): each `NodeResult.total` carries p05, p10, p50, p90 and p95 of effect plus everyday noise at every grid point, from the full Monte Carlo distribution.
- **Coverage** (DECISIONS P13) scores shock slots by their share of the top-ten score variance (hub included) and edge and player slots, given the shock, by the largest share of a top-ten non-hub node's remaining variance. The reference pass fixes priced-in and magnitude at their means and each analogue window's `z` at its mean, or at minus its scale when the window uses the fallback. A slot opens when `voi >= 0.02` and `confidence < 0.8`, whatever its current status; the rest keep theirs.
- **Diff passes.** `attribute` runs the current spec, the previous spec and each changed slot put back, all on the current seed at 500 runs (`CAUSE_RUNS`), so the app's quarter rule compares like with like.
- **Diff numbers round like the snapshot.** `replay` and `attribute` return final p10, p50 and p90 with the same 6-decimal rounding as `simulate`, so re-simulating a spec on its result's seed and run count gives exactly the published finals (tested in the app).
- **Checks, not flags.** `SimResult.few_analogues` is true with fewer than 3 analogues; `NodeResult.priced_in_conflict` is true on the hub as section 8.7 defines it. The app names them as flags.

## Test helpers

`ripple_testing.engine`, in the development-only `testing` package, holds the synthetic graphs (wide, chain and hypothesis-generated), the raw-simulation helper and the edge-induced component of property 3 used by the tests. Test modules cannot import from `conftest.py` under `--import-mode=importlib`.

## Property 3 (DECISIONS P18)

The edge-induced component `X` is computed with the shock family fixed as in the coverage reference pass (priced-in and magnitude at their means, analogue `z` at its mean or minus its scale). With the hub reaction sampled, its Student-t tails (df 2.5) dominate `r(X)` and 3,000 runs are not enough: on the key-person fixture 3 of 252 comparisons broke the 2% bound (worst 6.2%, edge `meta>avgo`, `n_eff` 2). With the shock fixed, 360 random comparisons (random seeds and factors over every edge of both fixtures) had a worst slack of 0.04%. This is also the setting the P18 validation script reports 0.3% for.

## Requests to bootstrap

- BUILD_SPEC rule 8 (section 3) says the seed is defined in "section 7.9"; it is in section 8.9.
