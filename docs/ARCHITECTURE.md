# Ripple: system architecture

*Written by Claude Fable 5.2, 4 December 2026. Vendor prices, model prices and API details are Fable's and have not been independently checked.*

**In one paragraph.** Ripple is a continuously refreshed knowledge base (company graph, event database, market data, evidence) with a thin live-research layer and a fast statistical simulator on top. A first answer comes from the knowledge base in about 10 seconds; live research then refines it over 2–4 minutes at roughly $3–5 per question. LLMs fill typed slots and choose among pre-registered categorical actions; code computes every number. The most important early test is not the agents: it is whether exposure-weighted propagation beats a plain sector-beta baseline. Test that in week 1.

---

## 1. Architecture overview

Four planes, with one rule across them: **LLMs write to slots; only code writes numbers that reach the UI.**

- **Knowledge plane (background, always on).** Ingestion builds a bitemporal company graph, event-analogue database, market-data store and evidence store.
- **Research plane (per question).** A code orchestrator runs planner, sub-agents, extraction, verification, scoring and a gap loop. Its output is a `ScenarioSpec` of typed slots, each with a distribution, confidence and evidence IDs.
- **Simulation plane.** A deterministic, seeded, vectorised Monte Carlo engine consumes the `ScenarioSpec` and emits versioned snapshots.
- **Delivery and trust plane.** An SSE stream to the UI, an append-only forecast ledger, a scorer, and a human review queue.

```mermaid
flowchart LR
  subgraph BG[Knowledge plane: continuous]
    ING[Ingestors: EDGAR, Asian filings, transcripts, news, market data]
    EXT[Batch extraction and verification]
    KB[(Graph, events, time series, evidence)]
    REV[Human review queue]
    ING --> EXT --> KB
    EXT --> REV --> KB
  end
  subgraph Q[Research plane: per question]
    SH[Shock structurer]
    PL[Planner]
    SA[Research sub-agents]
    XV[Extract, verify, score]
    GAP[Gap controller]
    SPEC[ScenarioSpec]
    SH --> PL --> SA --> XV --> SPEC
    XV --> GAP --> PL
  end
  subgraph SIM[Simulation plane]
    PRI[Event-study priors]
    PROP[Graph propagation]
    PLY[Player policy tables]
    MC[Monte Carlo engine]
    CAL[Options anchoring]
    PRI --> MC
    PROP --> MC
    PLY --> MC
    CAL --> MC
  end
  subgraph OUT[Delivery and trust]
    BUS[Event bus and SSE]
    UI[Timeline, network, ranking, players, log]
    LED[(Forecast ledger)]
    SC[Scorer and public record]
    NAR[Narrator]
  end
  U[User question] --> SH
  KB --> SH
  KB --> PL
  KB --> SPEC
  SA --> KB
  SPEC --> PRI
  SPEC --> PROP
  SPEC --> PLY
  KB --> CAL
  MC --> BUS --> UI
  MC --> NAR --> BUS
  MC --> LED --> SC
  SH --> BUS
  XV --> BUS
```

**Flow.** The question becomes a structured shock. The first `ScenarioSpec` is filled from the knowledge base alone and simulated immediately (snapshot v0). Research then fills or tightens slots; each material change triggers a re-simulation (v1, v2, …). Every snapshot is written to the ledger with pipeline and model hashes. Verified live findings are written back to the knowledge base, so later questions are cheaper.

---

## 2. Deep-research layer

### Orchestration

The orchestrator is ordinary code (a durable workflow), not an agent. It owns budgets, deduplication, deadlines and streaming.

1. **Structure the shock.** Output: `{event_type, target, magnitude, onset: sudden|planned, horizon, priced_in: prior + evidence needed, assumptions[]}`. Ask at most one clarifying question; otherwise proceed with stated, user-editable assumptions.
2. **Coverage report (code).** For the shocked node's 2-hop neighbourhood, list every slot with its value, confidence, age and **value of information (VOI)**: how much output variance the slot contributes, from a quick sensitivity pass on v0.
3. **Plan.** The planner sees only the coverage report and assigns **disjoint slot sets** to sub-agents, each with a search budget and a deadline. It may not assign slots already above the confidence threshold.
4. **Parallel sub-agents.** 6–10 agents search and fetch, then return **slot-fill proposals** (`slot_id`, value, unit, period, `doc_id`, verbatim quote). No prose.
5. **Extraction.** Fetched documents are snapshotted to object storage with a content hash; typed claims are extracted with quotes.
6. **Verification**, in three layers:
   - Deterministic: the quote must be a substring of the snapshot (after normalisation), the number must appear in the quote, and unit, period and entity must resolve.
   - Entailment: an independent small model answers "does this quote support this claim?" without seeing the extractor's reasoning.
   - Consistency: shares sum to at most 100%, values are compared against the knowledge base and other sources, and conflicts go to an adjudicator.
7. **Confidence scoring (code, not LLM).** See below.
8. **Gap loop.** Recompute VOI. If the top open slots still exceed the threshold and budget remains, re-plan for those slots only. Maximum 2 rounds. Unfilled slots keep wide priors and are flagged in the UI.

**Design note on citations.** Claude's Citations feature cannot be combined with structured outputs. The quote-span design gives a stronger guarantee anyway: a citation is valid only if code finds the quote in the stored document. Forced `tool_choice` is rejected on Opus 5.5, Sonnet 5.5 and Fable 5.2, so use structured outputs or `strict: true` tools with `auto`.

### Agent roles and tools

| Role | Model | Tools | Output |
|---|---|---|---|
| Shock structurer | Sonnet 5.5; Opus 5.5 if ambiguous | entity resolver, shock-template library, KB lookup | `Shock` |
| Planner / re-planner | Opus 5.5, effort high | coverage report, plan emitter | slot assignments and budgets |
| Link researcher (×2–4) | Sonnet 5.5 | EDGAR full-text and section fetch, Asian filings fetch, transcript search, web search/fetch, KB read | edge proposals |
| State gatherer | mostly code; Sonnet 5.5 for "already priced" news | market-data, options and consensus APIs; news from the last 72 hours | state slots, priced-in evidence |
| Analogue researcher (×1–2) | Sonnet 5.5 | event-DB query, web search | candidate events and feature tags only; **code computes the returns** |
| Player profiler (×1–2) | Sonnet 5.5 | transcripts, 8-Ks, proxy statements, news | player cards, action menu mapped to the action library |
| Extractor | Haiku 5.5 | none (document in, JSON out) | typed claims with quotes |
| Entailment checker | Haiku 5.5 | none | supported / not / partial |
| Conflict adjudicator | Opus 5.5 | evidence store read | resolution, or "keep both, widen" |
| Player agents | Sonnet 5.5; Opus 5.5 for the 1–2 most pivotal | player card, state bucket, action menu | probability over actions per state |
| Narrator | Opus 5.5 | simulation snapshot read | explanation that references value IDs |
| Offline adjudicator / auditor | Fable 5.2 | everything, read-only | weekly graph adjudication, post-mortems |

### Preventing duplicate and runaway search

- **Slot ownership.** One owner per slot per round; agents cannot write slots they do not own.
- **Shared query ledger.** Queries are normalised and embedded; near-duplicates (cosine above ~0.9) return the cached result and still count against budget.
- **Fetch cache** keyed by URL and content hash across all questions; filings are never fetched twice.
- **Hard budgets in code.** Per agent: search-use cap, token budget, wall-clock deadline. Per question: a dollar cap.
- **Marginal-gain stop.** End an agent when its last 3 tool calls produced no new verified slot and no confidence change.
- **Knowledge base first.** KB and filing lookups precede open web search, which is restricted to slots tagged "recent" or "not in KB".
- **Compact hand-offs.** Sub-agents return slot fills only, so the planner's context stays small.

### Model split

Prices per million tokens (input / output), per Fable: Haiku 5.5 $0.10 / $0.50, Sonnet 5.5 $2 / $10, Opus 5.5 $4 / $20, Fable 5.2 $8 / $40.

- **Haiku 5.5: all bulk reading** (extraction, entailment, news triage, entity tagging). Background work through the Batch API at half price with cached prompt prefixes.
- **Sonnet 5.5: tool-using workers and player agents.** Most live tokens go here.
- **Opus 5.5: low-volume judgment** (planning, adjudication, narration). Set effort explicitly.
- **Fable 5.2: offline only.** Weekly adjudication of contested high-impact edges, action-library design, post-mortems, later an opt-in "deep mode" planner. Keep it off the hot path: long turns, twice Opus's price, and not available under zero data retention, which some institutional buyers require.
- **Before locking the cascade**, measure Opus 5.5 at low effort against Sonnet 5.5 on the worker role.

### Confidence score (deterministic)

For a slot with independent sources *s*: `conf = 1 − Π(1 − tier_s × recency_s × match_s)`

- `tier`: 10-K/20-F disclosure 0.95, company IR 0.9, licensed vendor 0.7, reputable news 0.6, model inference 0.3, human-verified 0.98.
- `recency`: exponential decay with a half-life per slot type (revenue share 12 months, prices minutes).
- `match`: verifier outcome (exact 1.0, partial 0.6).
- Sources tracing to the same origin are collapsed to one.

`conf` maps to an effective sample size `n_eff`, which sets the width of the slot's distribution.

---

## 3. Precomputed vs on-demand

| Precomputed (knowledge base) | Refresh | Live per question |
|---|---|---|
| Company graph: customers, suppliers, rivals, index and ETF weights | On new filings; full re-extract quarterly | Edges missing or stale for this neighbourhood |
| Named-customer resolution ("Customer A" → a real name) | Weekly, with human review | Not done live |
| Event-analogue database with abnormal returns for firm and neighbours | Nightly | Shock-specific analogues the database lacks |
| Prices, factor returns, betas, realised volatility | Daily; intraday for hubs | Current snapshot |
| Options surfaces and implied moves | Daily; delayed intraday | Current snapshot |
| Transcripts, parsed and indexed | Within hours of the call | Targeted retrieval only |
| Propagation coefficients | Monthly | None; fixed per pipeline version |
| Player cards for ~100 recurring actors | Monthly and on events | Shock-specific framing and action menu |
| News | Rolling triage | Last 72 hours: what is already priced |

**Graph sources worth knowing:** US filers disclose customers above 10% of revenue, often without names (name resolution is inference, so lower confidence). Taiwan-listed companies publish monthly revenue. Japanese annual securities reports and Korean DART filings name major customers. Apple publishes an annual supplier list.

**Latency targets (warm knowledge base):**

| Stage | Latency | What exists |
|---|---|---|
| Shock card | under 3 s | Parsed shock, editable assumptions |
| Snapshot v0 | under 10 s | KB-only simulation, 2k runs, labelled preliminary |
| Snapshot v1 | 60–90 s | First research round merged, player branches in |
| Final | 3–4 min (p90 6 min) | Gap loop done, 10k runs, narrative |
| Deep mode (opt-in) | 10–15 min | Companies outside the covered universe |

**Cost per question (estimates, not measured):** structuring and planning $0.30; 8 Sonnet sub-agents $1.50; search and fetch fees $0.50; Haiku extraction and entailment $0.40; player policy tables $0.80; adjudication and narration $0.30; simulation under $0.01. **Typical total $3–5; hard cap $15; deep mode $10–20.** A repeat question on the same neighbourhood within 24 hours should cost under $1. Background refresh for ~600 companies: low thousands of dollars per month in model spend, dominated by data licences.

---

## 4. Data model and storage

**One Postgres for graph, events, evidence and ledger.** The graph is under 5k nodes and 100k edges; provenance and point-in-time history matter more than traversal speed. Load the neighbourhood into memory for simulation.

| Store | Technology | Contents |
|---|---|---|
| Graph | Postgres, bitemporal tables | `entity`, `edge`, `edge_evidence` |
| Events | Postgres | `event`, `event_reaction` (firm, window, abnormal return) |
| Time series | Parquet + DuckDB, then ClickHouse | Bars, factor returns, IV surfaces, consensus |
| Evidence | Postgres + object storage + pgvector | Snapshotted documents, spans, claims |
| Ledger | Postgres append-only, hash-chained; daily root hash published | Forecasts, resolutions, scores |
| Run state | Postgres | `ScenarioSpec` versions, query ledger, budgets |

```sql
edge (
  edge_id uuid, src_id, dst_id,            -- shock flows src -> dst
  type        enum(customer_of, supplier_to, rival, index_comember, owner, jv_partner),
  exposure_kind enum(rev_share, cogs_share, capacity_share, index_weight, overlap_score),
  exposure_mean float,                     -- e.g. 0.19 = 19% of dst revenue from src
  exposure_n_eff float,                    -- Beta concentration, from confidence
  p_exists    float,                       -- chance the link is real (inferred names)
  sign_prior  float,                       -- P(same-direction move); near 0.5 for rivals
  lag_class   enum(immediate, next_session, drift),
  lag_params  jsonb,                       -- fitted tau, shape; dst trading calendar
  period      daterange,
  confidence  float, tier enum, review_status enum(auto, human_verified, disputed),
  valid_from, valid_to,                    -- when true in the world
  recorded_at, superseded_at,              -- when we knew it (point-in-time queries)
  pipeline_version text
)
edge_evidence (edge_id, claim_id, weight)
claim (claim_id, doc_id, span_start, span_end, quote, value, unit,
       extractor_model, verifier_result, created_at)
document (doc_id, url, source_type, published_at, fetched_at, sha256, storage_uri)
```

**Why bitemporal:** "the graph as we knew it on date X" is one query, which makes honest backtests possible and lets any past forecast be reproduced.

---

## 5. Simulation engine

All quantities are abnormal returns (net of market and sector factors) on a time grid: 1, 5, 15, 30, 60 minutes, close, then daily to day 30.

### 5.1 Base reaction of the shocked company

- Classify the shock into an event class; the event database supplies the distribution of standardised abnormal returns `z = CAR / (σ_idio × √h)` per window.
- Analogues are weighted by a feature kernel (sudden vs planned, founder status, successor named, size, run-up). The LLM proposes analogues and tags features; code computes weights and returns.
- Shrink toward the class mean: `μ_post = (n_eff × μ_analogues + κ × μ_class) / (n_eff + κ)`. Student-t predictive with `n_eff − 1` degrees of freedom, so few analogues give fat tails automatically.
- Rescale by today's volatility: `r_0 = z × σ_implied × √h`.
- Apply the priced-in fraction: `r_0 × (1 − π)`, `π ~ Beta` from evidence.

### 5.2 Propagation

Total move for node *i* = factor channel + graph channel + noise.

- **Factor channel:** `β_i,theme × f`, the theme move implied by the shock ("the whole AI trade sells off"). Fit first so the graph is not credited for it.
- **Graph channel** on residuals: `g = (W + δW² + δ²W³) × r_0`, truncated at 3 hops, with `W_ij = sign_ij × κ(shock_class, edge_type, sector) × h(exposure_ij) × exists_ij`.
  - `κ` is a pass-through elasticity from pooled regression across historical events, and it depends on shock class: a demand cut passes to suppliers by revenue share; a key-person shock passes mostly through the factor channel.
  - `h` is concave; `δ < 1` is the per-hop decay.
- **Fundamental cross-check for demand shocks:** `Δrevenue = exposure × Δspend × pass-through` → earnings change. Flag big disagreements; not the estimator.
- **Timing:** fraction realised by time *t* is `F(t) = 1 − exp(−(t/τ)^k)` on each node's trading calendar. Lag classes: immediate (minutes), next session (Asian locals; their ADRs move first), drift (days; second-hop names, documented by Cohen and Frazzini, 2008).
- **Honesty note:** minute-level arrival order is defensible only for liquid first-hop names; elsewhere show wider time bands.

### 5.3 How uncertainty widens ranges

Each run samples: edge existence `Bernoulli(p_exists)`; exposure `Beta(mean, n_eff)`; rival sign `Bernoulli(sign_prior)`; `κ`, `δ`, `τ` from their posteriors; the Student-t base reaction; idiosyncratic noise at each node's implied volatility; and a **recalibration multiplier** fitted on the ledger so stated 80% ranges cover ~80% of outcomes. Weak evidence widens output mechanically. No LLM is asked how uncertain it feels.

### 5.4 Player branches without LLM-set prices

- An **action library** maps each categorical action to a pre-registered secondary shock with a historically estimated magnitude (e.g. "hyperscaler defers orders" = `customer_spend_cut`).
- Before the Monte Carlo loop, each player agent fills a **policy table**: per coarse state bucket, a probability over its menu, with rationale and precedent.
- Shrink toward base rates: `p = λ × p_LLM + (1 − λ) × p_base`, `λ` fitted on the ledger, starting near 0.5.
- In each run the engine samples actions from the tables and injects the mapped shocks. **Zero LLM calls inside the loop**, so 10k runs take seconds.
- Runs are clustered into 3–5 named scenarios with probabilities.

### 5.5 Anchoring to options

- **Baseline:** each node's market-implied distribution per horizon ("what the market expects").
- **Units:** moves also shown in implied-sigma terms.
- **Consistency bound:** a large priced-in probability and a large simulated magnitude cannot both hold given the tail mass options price; violations lower `π` and are flagged.
- **Difference view:** scenario range vs implied range per node, plus graph-implied vs market-implied co-movement. This is the product's distinctive output for analysts.
- **Engine:** NumPy or JAX, float32, online quantile sketches. 400 nodes × 60 steps × 10k runs ≈ 1–2 s on one CPU node. Seeds and input hashes stored for exact replay.

---

## 6. Streaming to the UI

**Transport:** server-sent events off a per-run ordered event log in Postgres (also the audit trail).

**Event types:** `shock.parsed`, `slot.status`, `evidence.added`, `edge.updated`, `sim.snapshot`, `sim.diff`, `player.policy`, `narrative.delta`, `run.done`.

**What the user sees:**

1. **0–3 s:** shock card with editable assumptions; editing forks a run that reuses cached research.
2. **By 10 s:** snapshot v0, fully playable, badged "preliminary", wide ranges.
3. **During research:** a slot board with VOI bars; edges solid when verified, dashed when inferred, pulsing while researched; findings stream into the event log with source links.
4. **Each new snapshot:** playhead kept, ranges animate, and a "what changed and why" entry links the change to its cause ("TSMC range narrowed: revenue share confirmed in 20-F"). Rank changes are flagged.
5. **Final:** 10k-run snapshot, named scenarios, narrative.

**Rules:** every displayed number is a value ID from a snapshot, clickable down to the highlighted quote in the source document. The narrator writes value-ID placeholders and cannot type a number. Re-simulate only on material change, at most every 20 s.

---

## 7. Evaluation and trust

**Core problem:** most what-ifs never happen, so the record is built around things that do resolve.

- **Standing forecast book:** templated conditional forecasts pre-registered before scheduled catalysts (e.g. capex guidance cuts at earnings), scored each quarter.
- **Hub-move days:** any day a hub moves more than 3σ is a natural experiment; score the predicted neighbour ranking and magnitudes. This accumulates fastest.
- **User scenarios that later occur**, matched by rule.

**Ledger entry:** forecast ID, time, pipeline hash, model IDs and training cutoffs, `ScenarioSpec` hash, per-node quantiles, branch probabilities, resolution rule. Append-only, hash-chained, daily root hash published. A pipeline change starts a new track.

| What | Metric |
|---|---|
| Ranges | CRPS, pinball loss, 50/80/95% coverage, PIT histogram |
| Exposure ranking | Spearman, NDCG@10 |
| Direction | Hit rate (rivals reported separately) |
| Timing | Error in time to half of the move |
| Player choices | Brier score vs base rates |

Baselines: sector beta only, options-implied only, naive revenue-share ranking. Publish skill vs baselines; report the player layer as an ablation.

**Lookahead guards:** the statistical engine with a point-in-time graph can be backtested on history. Anything an LLM touched is scored only on events after every model's training cutoff plus a 60-day buffer. Prompts telling a model to "ignore what it knows" do not work. Retrieval tools take an `as_of` date; forecasts are committed before the event window opens; a model-cutoff registry gates eligibility automatically.

**Human review of edges:** queue ranked by impact × uncertainty; reviewers accept, correct, reject or mark as inference; decisions stored as top-tier evidence, not overwrites. Mandatory review for anonymised-customer naming, exposure above 10% with confidence below 0.7, and conflicts. Weekly random audit of auto-accepted edges, precision published. Customer "this edge is wrong" reports feed the same queue. Phase 2 target: top 2,000 edges human-verified.

---

## 8. Tech stack and build order

| Layer | Choice |
|---|---|
| Backend and simulation | Python 3.12, FastAPI, NumPy/JAX, statsmodels or PyMC |
| LLM | Claude Messages API from a code orchestrator; structured outputs; prompt caching; Batch API for background |
| Durable workflows | asyncio + Postgres job table (phase 1); Postgres-backed durable execution, DBOS-style (phase 2); Temporal only if needed |
| Storage | Postgres 16 + pgvector; object storage; DuckDB/Parquet, then ClickHouse |
| Filings | SEC EDGAR direct (free; respect rate limits); TWSE/MOPS, EDINET, DART |
| Search | Claude's built-in web search and fetch (phase 1); evaluate Parallel, Exa, Tavily on ~50 of your own finance queries (phase 2) |
| Equities and options | Massive (formerly Polygon.io); ORATS for surfaces and implied-move history. Check display licences |
| Transcripts | 8-K exhibits + low-cost API (phase 1); licensed feed such as Quartr or Benzinga (phase 2) |
| Graph benchmark | An incumbent dataset (FactSet Revere, S&P, MSCI) **for validation only** |
| Frontend | Next.js, SSE, sigma.js or deck.gl, custom timeline scrubber |
| Observability | OpenTelemetry per run; cost and latency per slot |

**Phase 1: demo, ~4 weeks, one engineer.** Scenario: "a hub customer cuts spending X%", semiconductors, ~40 companies.

- **Week 1, the kill test:** hand-build ~150 edges from filings; on ~30 historical hub-move days, test whether exposure-weighted propagation beats sector beta on rank correlation. No LLMs, no UI.
- **Week 2:** event study and Monte Carlo engine with uncertainty sampling; options baseline; v0 snapshots.
- **Week 3:** minimal research layer: structurer, planner, 3 sub-agent types, Haiku extraction, quote verification, deterministic confidence, one gap round.
- **Week 4:** UI with timeline, network, ranking, source drill-down, streaming refinement; ledger table; one player type with a 3-action menu.
- **Skipped:** intraday steps, Asian filing pipeline (hand-enter), public scoring page, review UI.

**Phase 2: analyst MVP, ~3 months, 4–5 people** (two backend/data, one quant, one frontend, one part-time analyst-reviewer).

- **Month 1:** ingestion for ~300 large caps and ~150 Asian suppliers; bitemporal graph; review queue; ClickHouse; benchmark comparison.
- **Month 2:** full verification; player cards for ~100 actors; action library; intraday for first-hop names; standing forecast book before an earnings season.
- **Month 3:** public scored record; recalibration from the ledger; cost and latency hardening; 5–10 design-partner analysts; a second shock class.

**Riskiest unknowns:**

| Risk | Why it matters | De-risk early |
|---|---|---|
| Propagation adds little beyond sector beta | Numbers would be decoration | Week-1 kill test; if it fails, pivot to evidence-backed exposure mapping without price ranges |
| Graph coverage and naming | Anonymised customers, Asian gaps | 200-edge gold set in semis by week 2; measure precision/recall vs a licensed dataset |
| Too few analogues | Ranges too wide to act on | Hierarchical pooling; show five analysts the real widths and ask if the ranking alone is worth paying for |
| Record builds slowly | The moat takes years | Standing book plus hub-move-day scoring from day one |
| Player layer adds noise | Variance, cost, credibility | Ablation on the ledger; keep `λ` low until it beats base rates |
| Latency and cost creep | Agents wander | Budgets in code; per-slot dashboards; precompute repeats |
| Asian data and licences | Unclear access and terms | Scope vendors in month 1; ADRs as fallback |
| Regulatory framing | Could read as investment advice | Legal review before any public record; frame as research tooling |

---

## 9. Worked example: "What if Nvidia's CEO left suddenly?"

Figures are illustrative placeholders. This is a key-person shock, outside the first wedge, so it is a stress test.

| Time | Component | What happens |
|---|---|---|
| 0–2 s | Shock structurer | `{ceo_departure, NVDA, sudden, successor_named: false, 30d, priced_in ≈ 0.05}`; assumption chips; no clarifying question |
| 2–4 s | Coverage report | ~120-node neighbourhood. Strong: TSMC, packaging, memory, server makers, index weights. Weak: named hyperscaler shares, succession, recent news |
| 4–9 s | Simulation v0 | Class prior for sudden founder-CEO exits, factor-heavy `κ`; 2k runs; preliminary, wide |
| 5–8 s | Planner | 8 agents: analogues ×2, succession/board, hyperscaler dependence ×2, supplier refresh, rivals, already-priced news |
| 8–70 s | Sub-agents | ~80 searches, ~120 fetches; ~25 analogue events (Apple 2011, Intel 2018 and 2024, sudden medical leaves); code pulls their returns |
| 20–80 s | Extract and verify | ~300 claims; ~10% fail quote check; two conflicts to Opus, resolved "keep both, widen" |
| 60–85 s | Players | Board, 4 hyperscalers, 2 rivals, TSMC; menus mapped to the action library; policy tables shrunk to base rates |
| ~90 s | Simulation v1 | Analogue-weighted base reaction, fat tails; factor channel carries most neighbour impact; Asian locals next session, ADRs first; rivals straddle zero |
| 90–170 s | Gap loop | Successor credibility and committed hyperscaler orders researched; purchase commitments verified |
| ~180 s | Final | 10k runs in ~2 s; scenarios: orderly internal succession / interim plus search / customers accelerate diversification; all shown against options ranges |
| 180–200 s | Narrator | Explains drivers with value-ID placeholders, names the three weakest slots |
| ~200 s | Ledger | Committed; ranking registered against the next Nvidia hub-move day |
| After | Knowledge base | Verified edges written back; 4 inferred hyperscaler edges sent to review |

About $4–5 per run; first useful picture ~9 s; final ~3.5 min.

---

## Sources (gathered by Fable)

- [S&P Global: business relationships analytics](https://www.spglobal.com/market-intelligence/en/solutions/products/business-relationships-analytics)
- [S&P Global research, Dec 2025: how company performance transmits through supply chains](https://www.spglobal.com/market-intelligence/en/news-insights/research/2025/12/in-it-together-how-company-performance-transmits-through-supply-chains)
- [MSCI Supply Chain Intelligence](https://www.msci.com/data-and-analytics/climate-solutions/supply-chain-intelligence)
- [Massive (formerly Polygon.io): historical Greeks and implied volatility](https://massive.com/blog/historical-greeks-and-implied-volatility-expand-massives-options-data)
- [ORATS Data API](https://orats.com/data-api)
- [Parallel: web search APIs for AI agents, 2026 (vendor-authored)](https://parallel.ai/articles/the-honest-2026-comparison-web-search-apis-for-ai-agents)
- [Tavily: Exa vs Parallel benchmarking (vendor-authored)](https://tavily.com/blog/exa-vs-parallel-benchmarking-retrieval-apis-for-ai-agents-in-2026)
- [A Test of Lookahead Bias in LLM Forecasts (arXiv 2512.23847)](https://arxiv.org/html/2512.23847v1)
- [The Memorization Problem (arXiv 2504.14765)](https://arxiv.org/html/2504.14765v2)
- [Lookahead bias in LLM macro forecasts (arXiv 2601.07992)](https://arxiv.org/html/2601.07992v1)
- [Quartr API pricing](https://quartr.com/pricing/api)
- [Benzinga conference call transcripts API](https://www.benzinga.com/apis/cloud-product/conference-call-transcripts/)
- [Durable execution for AI agents compared (HackerNoon)](https://hackernoon.com/durable-execution-for-ai-agents-langgraph-dbos-inngest-and-temporal-compared)

Not verified: Anthropic's per-search fee for built-in web search, licence costs for incumbent supply-chain datasets, Asian market-data vendors.
