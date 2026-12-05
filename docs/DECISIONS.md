# Ripple: decision log

*Lead architect's decisions for the Phase 1 build, 4 December 2026. `docs/BUILD_SPEC.md` is the binding text; this file records why. Package-level choices go in each package's own `DECISIONS.md`.*

## Decisions

| # | Decision | Options considered | Choice | Reason |
|---|---|---|---|---|
| 1 | Database | Postgres 16 (as in the architecture); SQLite | SQLite, one file, WAL | No Docker or Postgres on the machine; the graph is tiny; the schema uses portable types and keeps the bitemporal columns, so the move to Postgres in Phase 2 is mechanical |
| 2 | Time-series store | Parquet plus DuckDB; a table in SQLite | `price_bar` table in SQLite | About 100k rows; one store, one backup, one connection |
| 3 | Frontend | Next.js rewrite; vanilla static site | Vanilla ES modules served by the API server | The approved UI is already polished vanilla code; rewriting risks the look and adds a build chain for no Phase 1 benefit |
| 4 | Ports and start-up | Separate API and web servers; one server | One server on `127.0.0.1:8787`, started by `make run` | Nothing to proxy, no CORS, one command |
| 5 | Project layout | Four separate Python projects; one uv project with five import packages | One project, one lockfile, one owner per top-level directory | Parallel builders cannot collide, and there is a single environment to reproduce |
| 6 | Shared code | Each package defines its own types; one contracts package | `contracts/ripple_contracts/` only, created by a bootstrap step before the builders start | Interfaces fit on the first try only if there is exactly one definition; the same step creates the root files nobody else may edit |
| 7 | Shared test doubles | Each builder writes its own fakes; shared fakes | `InMemoryKB`, `FakeEngine`, `FakeFilingSource` in the contracts package | Three builders test against the same fake knowledge base, so their assumptions cannot drift |
| 8 | Who owns the run pipeline | The app; the research package | Research owns the orchestrator; the app only stores and streams its events | Matches the architecture; gives the app a single interface (a stream of events) that is easy to fake |
| 9 | Engine input | Engine reads the knowledge base while simulating; engine is a pure function of a spec | `simulate` is a pure function of `ScenarioSpec`; only `build_spec` reads the knowledge base | Exact replay from a stored spec; the engine tests need only a JSON fixture |
| 10 | Where sampled numbers live | On edges; on slots; both | Slots and parameters are the only numeric inputs to simulation; edges carry structure and provenance | One source of truth for research to update and for value-of-information to vary |
| 11 | Edge direction and naming | Architecture's `customer_of` / `supplier_to`; role of destination | `type` is the role of `dst` relative to `src` (`supplier`, `customer`, `rival`), shock flows `src → dst` | Removes the most likely source of mismatched signs between builders |
| 12 | Units | Fractions everywhere; percent points for moves | Moves in percent points, shares and probabilities as fractions | Moves go straight to the screen; exposures stay in the form filings use |
| 13 | Universe | Pure AI-infrastructure names; include Apple and its chip suppliers | 42 companies, 7 hubs, Apple included | Apple's supplier links are the best-disclosed in the sector, which makes the kill test fairer; all tickers were checked against yfinance today |
| 14 | Asian listings | Local tickers for everything; ADRs where they exist | ADR or US listing where one exists (TSMC, ASE, ASML), local otherwise; alternates stored | The user's instruction; ADRs share the US calendar, which simplifies alignment |
| 15 | Abnormal returns | Net of market and sector; net of market only with a separate theme factor | Net of regional market; theme = semiconductor ETF net of market | The theme is one of the two channels being modelled, so it must not be removed before the test |
| 16 | Kill-test verdict rule | Any positive difference; a fixed margin with a significance check | PASS needs +0.05 mean Spearman over sector beta, 90% bootstrap confidence, and no worse NDCG@10 | A small sample needs a rule fixed in advance; otherwise any result can be read as a pass |
| 17 | Kill-test fitting | Fit on all days; leave one day out | Leave one day out | The propagation coefficients must not see the day they are scored on |
| 18 | Asian timing in the kill test | Same date; next date; both | Sum of local dates d and d+1 | Hub news lands on either side of the Asian session; daily data cannot tell which |
| 19 | Demand shocks | Pass the buyer's own share-price move to suppliers; pass the spending cut through revenue share | Spending cut × revenue share × a revenue-to-price elasticity; the buyer's own price move is not propagated | A buyer's shares can rise on a cut while its suppliers fall |
| 20 | Hub reaction | One horizon; two event-study windows | Reaction (first session) and drift (sessions 2–21), each a shrunk Student-t | Two windows are what daily data supports; fat tails come from the small sample automatically |
| 21 | Analogue weighting | Fitted kernel; fixed Hamming kernel | Fixed kernel, bandwidth 1 | Too few events to fit a bandwidth; documented as a prior |
| 22 | Intraday timing | Fit from minute bars; hand-set arrival curves | Hand-set curves on a fixed scenario clock, flagged as priors | No intraday data in Phase 1; the architecture already says minute order is defensible only for liquid first-hop names |
| 23 | What the chart band shows | Total price range including everyday noise; the shock's effect only | Band is the shock's effect; the total range is carried separately and shown in the drawer and the ledger | With noise included every company looks alike at 30 days; the ledger still records the full range for honest scoring |
| 24 | Implied volatility | Leave it out; a proxy | EWMA realised volatility behind the market-data adapter, labelled a proxy in data and on screen | No free options data; the anchoring works structurally and swaps to a real feed without code changes elsewhere |
| 25 | Player | Several players as in the mock; one | One player type, `peer_buyers`, three actions (`hold`, `trim`, `counter`) mapped to pre-registered secondary shocks | Scope; actions are categorical and their sizes are fixed priors, so no model sets a price |
| 26 | Scenarios | Cluster runs statistically; group by the player's action | Group by sampled action | Deterministic, explainable and enough for one player |
| 27 | Text on screen | Narrator model; code templates | Code templates with value-ID tokens | Works without credentials and cannot type a number; the narrator is deferred |
| 28 | Verification | Deterministic plus entailment model; deterministic only | Deterministic only (quote in snapshot, number in quote, entities resolve) | Matches the architecture's Phase 1 list; entailment is deferred |
| 29 | What sub-agents return | Values; leads | Leads (where to look); Haiku extracts quotes; code parses and checks the number | Keeps every stored number tied to a verified quote |
| 30 | Offline mode | Canned snapshots; replay of model outputs only | Replay model outputs; run fetch, verification, scoring, simulation and ledger for real | The demo exercises the real pipeline, and fixtures cannot drift from the code |
| 31 | Fixtures | Wait for credentials to record; hand-author | Hand-authored from real filings now; a recorder writes the same format once credentials exist | The app must be demoable without a key |
| 32 | Questions without a fixture, offline | Refuse; answer from the knowledge base | Knowledge-base-only result, flagged | Any universe company still gives a useful answer |
| 33 | Assumption changes | Full re-run; fork | Fork the parent run, reuse its research, re-simulate | Under three seconds, as the UI promises |
| 34 | Models | As briefed | Opus 5.5 planner, Sonnet 5.5 structurer, sub-agents and player, Haiku 5.5 extraction; no Fable on the hot path | Architecture model split |
| 35 | Structured output | Forced tool choice; structured outputs | Structured outputs and strict tools with automatic tool choice | Forced tool choice is rejected by these models |
| 36 | Cost cap | Architecture's $15; lower | $5 per question by default, configurable | A prototype default that cannot surprise; see "Needs the user" |
| 37 | Seed exposures without a disclosed size | Skip the edge; estimate a number; class prior | A fixed, documented class prior with very low weight, flagged inferred | Keeps real relationships in the graph without inventing a figure |
| 38 | Seed documents in a public repository | Full filings; trimmed public filings; none | Trimmed SEC and company-published text only; no news text | Quote checks need stored text; public filings are safe to keep |
| 39 | Price data in the repository | Commit a cache; fetch on first run | Not committed; fetched on first `make run` | Yahoo data is not ours to republish |
| 40 | Company logos | Reuse the mock's logos; initials | Real logos, with initials as fallback | The user chose logos on 4 December 2026, knowing the repository is public. Logos are trademarks of their owners, used only to identify each company; sources are listed in `app/web/assets/logos/manifest.json` |
| 41 | Task runner | make; just | make | Already on the machine |
| 42 | Type checker | mypy strict; pyright strict | mypy strict with the Pydantic plugin | All-Python toolchain |
| 43 | Comments and docstrings | Docstrings on public functions; none | None anywhere, enforced by a CI script and ruff | The user's instruction; meaning lives in names, types and the READMEs |
| 44 | Tests and network | Allow live calls; block | Sockets blocked under pytest; live checks are explicit commands | Reproducible CI on a public repository |
| 45 | Coverage floors | One global number; per package | Contracts 95, engine 90, research 85, data 80, app 80, frontend pure modules 80 | Highest where the maths and contracts live |
| 46 | Git during the build | Builders commit; coordinator commits | Builders never write to git; the coordinator commits after each review | Four agents share one working tree |
| 47 | If the kill test fails | Stop the build; continue and escalate | Finish the build, show the verdict, pause before any external demo and ask the user | The engine and UI are needed either way; the pivot is a product decision |

## Needs the user

None of these blocks the build. Each has a default that is already in place.

1. **Claude access and spending.** Live research needs an Anthropic key or sign-in, and each question then costs roughly $3–5. *Default:* the app runs in replay mode with no key and no cost; when you add a key, each question is capped at $5 unless you raise it.
2. **Price data.** Prices come from Yahoo Finance through an unofficial library. That is fine for a private prototype, not for a product others pay for or rely on. *Default:* keep Yahoo for now, label it on screen, never publish the raw prices; budget for a paid feed (prices and options) before showing this to customers.
3. **The public repository.** Three small calls: whether to show company logos (they are trademarks), which licence the code carries, and whether "Ripple" stays as the name (it is also a well-known crypto company). *Decided:* real company logos (user, 4 December 2026). *Default for the rest:* no licence file (all rights reserved), "Ripple" as a working title.
4. **SEC contact address.** The SEC asks automated readers to identify themselves with a contact email. *Default:* a generic placeholder, never your details; if the SEC starts refusing requests, give us a non-personal project address.
5. **Advice wording.** The app shows price ranges for real companies, which can read as investment advice. *Default:* a "research prototype, not investment advice" line on every screen; get a legal view before sharing it outside your own circle.
6. **Only if the kill test fails.** If links between companies do not predict moves better than the plain sector effect, the honest product is an exposure map without price ranges. *Default:* we finish the build, show you the result, and wait for your call before any outside demo.

## Coordinator pins after bootstrap (4 December 2026)

These resolve small gaps the bootstrap found between the spec and the shared fakes. The fakes in `contracts/ripple_contracts/testing/` are the reference; builders A and C match them.

| # | Topic | Pinned behaviour |
|---|---|---|
| P1 | Ledger hash | The hashed content excludes both `entry_hash` and `ledger_id` (the id is derived from the hash) |
| P2 | Current graph | An edge version is current when `superseded_at IS NULL AND valid_to IS NULL` |
| P3 | `upsert_edge` | An open incoming version supersedes the current open version of the same `edge_id`; a closed incoming version supersedes only the version with the same `valid_from`; `superseded_at` is the incoming `recorded_at` (no clock reads) |
| P4 | Ledger order | `ledger_entries` returns newest first |
| P5 | Claim IDs | `sha256(f"{doc_id}:{span_start}:{span_end}:{slot_kind}").hexdigest()[:16]`, shared by data and research |
| P6 | Empty settings | `Settings` uses `env_ignore_empty=True`; an empty `ANTHROPIC_API_KEY` counts as absent |
| P7 | Research mode for health | `ripple_research.resolve_research_mode(settings) -> ResearchMode` is the one place that turns `auto` into `live` or `offline`; the app calls it by name and never reads the key; explicit settings win |
| P8 | App wiring | The app container finds `ripple_data.open_kb`, `ripple_data.open_filing_source`, `ripple_engine.create_engine` and `ripple_research.create_orchestrator` by name at runtime; fakes mode stores runs in `var/ripple_fakes.db` so it never creates `var/ripple.db` |
| P9 | Total band quantiles | `Band` carries `p05`, `p10`, `p50`, `p90`, `p95`. The engine computes all five from its runs; the ledger's `total_p05..p95` copy them at the final horizon. Nothing derives tail quantiles from a distributional assumption |
| P10 | Credential check | `resolve_research_mode` asks the Anthropic SDK whether it resolved a credential (`AsyncAnthropic()` has a non-empty `api_key` or `auth_token`); Ripple code never reads, logs or stores the key; the probe is injectable for tests |
| P11 | Query ledger | Research keeps the query ledger in memory per run in Phase 1; no `KnowledgeBase` method is added |
| P12 | Value IDs for drawer figures | Grammar adds `n:{id}:d:{k}` (driver share), `sc:{id}:hub` (hub median in a scenario) and total quantiles `p05,p50,p95`; every figure carries its own ID and resolves to its own provenance |
| P13 | Value of information by slot family | Shock slots (`shock:*`) keep the score-variance share over the ten largest nodes, hub included. Edge and player slots are scored given the shock: shock slots are fixed (means; analogue `z` at minus its scale when the fit is the fallback), and VOI is the largest share of any top-ten non-hub node's remaining final-effect variance that fixing the slot removes. Parameters stay sampled. One open threshold for both families: `voi ≥ 0.02` and `confidence < 0.8`; gap round stays at `voi ≥ 0.05`. Reason: the hub's own reaction carried about 98% of the old score, so no exposure slot could ever open and research never checked the graph. BUILD_SPEC 8.7 and 12.2 hold the exact definition |
| P14 | Convergence and diff tolerances scale with spread | Convergence test: 2,000-run and 10,000-run final medians of each top-five node differ by less than `max(0.25, 0.025 × W)` points, `W` being the node's final 80% effect width (`p90 − p10`). `diff` reports a median move only above `max(0.3, 0.03 × W)`. Reason: median noise at 2,000 runs grows with the node's spread (up to 0.43 points on the widest fixture node across 40 seeds, about 1.5% of `W`), so a fixed 0.25 passed by seed luck and a fixed 0.3 could report noise between v1 and final as a change |
