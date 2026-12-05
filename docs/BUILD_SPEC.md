# Ripple: Phase 1 build spec

*Single source of truth for the Phase 1 build. Written by the lead architect on 4 December 2026. It implements `docs/ARCHITECTURE.md` (the design) and `docs/ui-reference.html` (the approved look). Where this file and the architecture disagree, this file wins for Phase 1; every such simplification is logged in `docs/DECISIONS.md`.*

**How to read this.** Sections 1–3 bind everyone. Section 4 (contracts) is copied verbatim into code. Sections 5–11 specify each plane. Section 12 gives one work package per builder. Section 13 is integration. Builders work in parallel, in disjoint directories, and do not talk to each other: if something is not pinned here, choose the simplest option consistent with the contracts and record it in your package's `DECISIONS.md`.

**The one rule.** LLMs write to typed slots and pick among pre-registered categorical actions. Only code computes numbers that reach the UI, and every displayed number resolves to a value ID that traces to slots, evidence quotes and source documents.

---

## 0. Scope

**In scope (Phase 1, "real demo").** The first wedge: *a hub company has a shock: who is exposed, how much, how soon.* Semiconductors and AI infrastructure, 42 companies including Asian suppliers. Two shock classes: `customer_spend_cut` (the wedge) and `key_person_departure` (the showcase question "What if Nvidia's CEO left?").

- The week-1 kill test.
- Event-study plus Monte Carlo engine with uncertainty sampling.
- Minimal research layer: structurer, planner, three sub-agent types, Haiku extraction, quote verification, deterministic confidence, one gap round.
- Streaming of snapshots v0, v1 and final over SSE.
- Forecast ledger table (append-only, hash-chained).
- One player type with a three-action menu.
- The UI rebuilt from `ui-reference.html`, same look and interactions, fed by the real backend.
- Fully demoable with no Anthropic credentials (offline replay mode).

**Deferred to Phase 2 (do not build).**

| Deferred | Phase 1 stand-in |
|---|---|
| Postgres, pgvector, object storage, ClickHouse | One SQLite file plus document text files on disk |
| Real options data (implied volatility, implied moves) | EWMA realised-volatility proxy behind the market-data adapter, labelled as a proxy in data and UI |
| Licensed price feed | yfinance behind the same adapter, marked prototype source |
| Intraday bars and fitted minute-level timing | Daily bars; intraday shape is a hand-set prior, flagged `timing_confidence = "prior"` |
| Trading-calendar-aware timing | Calendar hours on a fixed scenario clock |
| Asian filing pipelines (MOPS, EDINET, DART) | Hand-entered edges from English annual reports and counterpart US filings |
| Entailment checker, conflict adjudicator | Deterministic quote verification only; conflicts keep both sources and widen |
| Narrator LLM | Code templates with value-ID placeholders |
| Embedding-based query dedupe | Exact match on normalised query text |
| More than one player type; pivotal-player Opus agents | One player type, `peer_buyers` |
| Feature-kernel fitting, hierarchical pooling, PyMC | Hamming kernel with a hand-set bandwidth; normal shrinkage |
| Recalibration from the ledger, scorer, public record page | Multiplier fixed at 1.0; ledger is written, not scored |
| Human review queue and UI | `review_status` column only |
| Standing forecast book, lookahead registry | Model IDs and cutoffs stored in each ledger entry |
| Durable workflow engine | asyncio task per run; event log in SQLite allows stream resume |
| Deep mode, companies outside the universe, alerts, sharing, auth | Not present; UI shows a toast |
| Point-in-time graph backtests | Bitemporal columns are written; the kill test uses the latest edge versions and says so |
| Next.js, sigma.js | Vanilla ES modules and SVG |

---

## 1. Repository layout

The git repository root is `ripple/`. It is public: nothing personal, no secrets, no licensed data, professional quality throughout.

```
ripple/
  pyproject.toml  uv.lock  Makefile  .env.example  .gitignore  README.md      owner: bootstrap
  .github/workflows/ci.yml                                                    owner: bootstrap
  tools/check_no_comments.py                                                  owner: bootstrap
  docs/            ARCHITECTURE.md  BUILD_SPEC.md  DECISIONS.md  ui-reference.html   owner: lead
  contracts/       ripple_contracts/  tests/  README.md                       owner: bootstrap
  data/            ripple_data/  seed/  reports/  tests/  README.md  DECISIONS.md   owner: builder A
  engine/          ripple_engine/  tests/  README.md  DECISIONS.md            owner: builder B
  research/        ripple_research/  fixtures/  tests/  README.md  DECISIONS.md     owner: builder C
  app/             ripple_app/  web/  tests/  package.json  package-lock.json  eslint.config.js  README.md  DECISIONS.md   owner: builder D
  var/             ripple.db  docs/  prices/  logs/                           git-ignored runtime state
```

Rules:

- **One owner per top-level directory.** A builder creates and edits files only inside its own directory. Nobody but bootstrap edits root files or `contracts/`.
- **The shared contracts package lives in exactly one place:** `contracts/ripple_contracts/`. It holds the Pydantic models, enums, protocols, settings and test fakes of section 4. No other package redefines any of them.
- **Import direction:** `ripple_contracts` imports nothing from the project. `ripple_data`, `ripple_engine` and `ripple_research` import only `ripple_contracts`. `ripple_app` imports all four. `ripple_engine` and `ripple_research` never import each other or `ripple_data`; they receive a `KnowledgeBase`, `Engine` or `FilingSource` by injection.
- **Across package boundaries only contracts models and primitives travel.** No pandas or NumPy objects, no dicts of unknown shape.
- **Git:** builders never run git write commands (`add`, `commit`, `push`, `stash`, `checkout`). The coordinator commits each package after its review.
- **Missing dependency or contract gap:** do not edit root files or contracts. Write the request in `<package>/DECISIONS.md` under "Requests to bootstrap", work around it locally, and report it at hand-off.

**Bootstrap (package 0) lands before the four builders start.** It is small and is done by the coordinator or one short agent run: root files, `contracts/` (models copied verbatim from section 4, plus `testing`), CI, the comment check, an empty importable package in each builder directory (`__init__.py` only), and `uv sync` producing the committed lockfile. Section 12.0 defines it.

---

## 2. Stack decisions

| Area | Decision | Reason |
|---|---|---|
| Language | Python 3.12, managed by `uv`; one project at the repo root with one committed `uv.lock` | One environment, reproducible, nothing to keep in sync |
| Packaging | One distribution `ripple`; hatchling; five import packages (`ripple_contracts`, `ripple_data`, `ripple_engine`, `ripple_research`, `ripple_app`) installed editable | Disjoint directories without multi-project overhead |
| Database | SQLite, WAL mode, one file `var/ripple.db`, accessed through `sqlite3` from the standard library | No Docker or Postgres on the machine; the graph is under 5k nodes; the DDL in section 5 uses only portable column types so it ports to Postgres in Phase 2 |
| Documents | Plain-text snapshots at `var/docs/<sha256>.txt`; seed copies committed under `data/seed/docs/` | Quote verification needs the exact stored text |
| Time series | `price_bar` table in the same SQLite file | About 100k rows; one store is simpler than Parquet plus DuckDB |
| Market data | `yfinance` behind the `MarketDataSource` protocol, `source = "yfinance_prototype"` | The user asked for it; unofficial, so replaceable by Massive or ORATS without touching callers |
| Implied volatility | EWMA realised volatility (λ = 0.94) served by the same adapter with `iv_source = "proxy_ewma_realised"` | No free options data; anchoring works structurally |
| Filings | SEC EDGAR direct, one shared rate-limited client (8 requests per second, below the SEC limit of 10), User-Agent from `RIPPLE_SEC_USER_AGENT`, default `Ripple research prototype contact@example.com` | Free and reachable; never the user's details |
| Numerics | NumPy (float64, vectorised), SciPy for distributions and rank statistics | 42 nodes × 32 steps × 10k runs is well under a second; JAX is unnecessary |
| API server | FastAPI on uvicorn, single process, asyncio | SSE and background runs in one process |
| Streaming | Server-sent events from a per-run ordered event log in SQLite | Resumable with `Last-Event-ID`; the log is the audit trail |
| LLM | Anthropic Python SDK, Messages API, driven by a code orchestrator; structured outputs; no forced `tool_choice` | Matches the architecture; the orchestrator owns budgets and deadlines |
| Models | `claude-opus-5-5` (planner), `claude-sonnet-5-5` (structurer, sub-agents, player), `claude-haiku-5-5` (extraction). No Fable on the hot path | Architecture model split |
| Frontend | Vanilla static site (HTML, CSS, ES modules, SVG), no build step, served by the API server at `/` | The approved UI is already polished vanilla code; a framework rewrite risks the look for no Phase 1 gain |
| Ports | One port: `127.0.0.1:8787` serves both API (`/api/*`) and UI (`/`) | Nothing to proxy, no CORS |
| Task runner | `make` | Preinstalled on macOS |
| One command | `make run` (builds the knowledge base on first use, then serves) | See section 3.3 |
| Lint and format | `ruff` | One fast tool |
| Types | `mypy --strict` with the Pydantic plugin | All-Python toolchain, strict by default |
| Tests | `pytest`, `hypothesis`, `pytest-asyncio`, `pytest-cov`, `pytest-socket` | Property tests for the maths; sockets blocked in tests |
| Logging | `structlog`, JSON lines in production format, key-value in development | Structured, greppable per run |
| Config | `pydantic-settings`, prefix `RIPPLE_`, one `Settings` class in contracts | Typed, documented in `.env.example` |
| Frontend checks | `eslint` (flat config) and `node --test` | Lint and unit-test the modules without a bundler |

**Runtime dependencies (bootstrap pins exact versions with `==` at resolution time):** `pydantic`, `pydantic-settings`, `numpy`, `scipy`, `pandas`, `yfinance`, `httpx`, `fastapi`, `uvicorn`, `sse-starlette`, `anthropic`, `structlog`, `typer`, `beautifulsoup4`, `lxml`. **Development:** `ruff`, `mypy`, `pandas-stubs`, `scipy-stubs`, `types-beautifulsoup4`, `lxml-stubs`, `pytest`, `pytest-asyncio`, `pytest-cov`, `pytest-socket`, `hypothesis`. **Frontend development (in `app/package.json`):** `eslint`, `@eslint/js`, `globals`.

---

## 3. Engineering standards (binding on every work package)

The user's bar is "very good engineering is a must", and the repository is public. These rules are part of every definition of done.

### 3.1 Code rules

1. **No comments and no docstrings, anywhere.** This covers Python, JavaScript, CSS, HTML, SQL, TOML, YAML, Makefile and `.env.example`: no explanatory comments, no commented-out code, no TODO markers, no section banners, no module, class or function docstrings. Meaning comes from names, types, small functions and module structure. Explanations live in package READMEs, package `DECISIONS.md` files and this spec. The only permitted comment tokens are those a tool requires: a shebang line, `# type: ignore[code]` and `# noqa: CODE` with a specific code (avoid both), and a licence header if one is ever added. Markdown, JSON, CSV and text fixtures are outside this rule. The code blocks in this spec that are copied verbatim (section 4 and section 5) already comply.
2. **Small, focused modules.** Soft limits: 300 lines per file, 40 lines per function, cyclomatic complexity 10. One responsibility per module. No `utils.py` or `helpers.py` grab-bags.
3. **Types.** `mypy --strict` passes with zero errors over all five packages and their tests. `disallow_any_explicit = true` everywhere except named third-party adapter modules (`ripple_data/sources/yfinance_source.py` and any module listed in a per-module override with a reason in that package's `DECISIONS.md`). No `Any`, untyped dict or DataFrame crosses a package boundary. Public functions take and return contracts models or primitives.
4. **Lint and format.** `ruff format --check` and `ruff check` pass with zero findings. Rule set: `E, F, W, I, B, UP, SIM, RUF, ERA, ANN, C4, PT, TID, BLE, T20, N, C90, PLR0915, S` (with `S101` allowed in tests). Line length 100. Docstring rules (`D`) stay off.
5. **Errors.** No bare `except`, no `except Exception` without re-raise or a typed domain error. Each package defines its errors in `errors.py`, deriving from `ripple_contracts.errors.RippleError`. External failures (network, LLM, SQLite) are caught at the adapter, logged with context, and surfaced as typed errors; the run pipeline converts them to `run.error` events. The server never returns a stack trace.
6. **Logging.** `structlog` only; no `print`. Every log line inside a run binds `run_id`. Cost, latency and token counts are logged per LLM call.
7. **Configuration.** Read only through `ripple_contracts.settings.Settings`. No `os.environ` elsewhere. Every setting appears in `.env.example` with a safe default. Secrets are never committed, logged or written to fixtures.
8. **Determinism.** Every random draw comes from a `numpy.random.Generator` created from an explicit seed. The seed of a simulation is derived from the spec hash (section 8.9). No wall-clock time, unordered-set iteration or dict-order dependence in anything hashed. Snapshots store `seed`, `spec_hash`, `engine_version` and `pipeline_version`; identical inputs give byte-identical snapshot JSON apart from `created_at` and `snapshot_id`.
9. **Privacy.** No personal details in any outbound request, fixture, log or committed file.
10. **Frontend.** ES modules, one concern per file, no file over 300 lines, no global variables, no inline scripts or inline event handlers, no external network requests, no dependencies at runtime. `eslint` passes with zero findings using `@eslint/js` recommended plus `eqeqeq`, `no-var`, `prefer-const`, `no-implicit-globals`, `no-unused-vars`, `no-shadow`, `max-lines` 300, `max-lines-per-function` 60, `complexity` 12.

### 3.2 Tests

- **No network in tests.** `pytest-socket` runs with `--disable-socket --allow-unix-socket`; HTTP and LLM interactions use recorded fixtures or fakes. Live checks exist only as explicit CLI commands (for example `make killtest`, `ripple-data build`), never under `pytest`.
- **Unit tests per module**, named `test_<module>.py`, asserting behaviour rather than implementation.
- **Property tests (`hypothesis`) wherever there is maths.** Minimum set for the engine is listed in section 12.2; data and research have their own lists.
- **Integration tests with fixtures** in every package, using `ripple_contracts.testing`.
- **Coverage floors (branch coverage, enforced in CI per package):** contracts 95%, engine 90%, research 85%, data 80%, app (Python) 80%. Frontend pure modules (`format`, `time`, `values`, `interpolate`, `layout`, `sse-parse`): 80% line coverage via `node --test --experimental-test-coverage`.
- Tests are deterministic and run in under 60 seconds per package.

### 3.3 Make targets (root `Makefile`, owned by bootstrap)

| Target | Does |
|---|---|
| `make setup` | `uv sync --frozen`, `npm ci --prefix app` |
| `make lint` | `ruff format --check .`, `ruff check .`, `python tools/check_no_comments.py`, `npm run lint --prefix app` |
| `make typecheck` | `mypy` over the five packages and tests |
| `make test` | `pytest` per package with its coverage floor, then `npm test --prefix app` |
| `make check` | `lint`, `typecheck`, `test` |
| `make data` | `uv run ripple-data build` (loads the seed, fetches prices, computes market state, events and parameters into `var/ripple.db`) |
| `make killtest` | `uv run ripple-data killtest` (writes `data/reports/kill_test.md` and `.json`) |
| `make run` | Runs `make data` if `var/ripple.db` is missing, then `uv run ripple serve` on `127.0.0.1:8787` |

### 3.4 Continuous integration

`.github/workflows/ci.yml`, on push and pull request, on `ubuntu-latest`:

- Job `python`: install `uv`, `uv sync --frozen`, `ruff format --check`, `ruff check`, `python tools/check_no_comments.py`, `mypy`, `pytest` with coverage floors.
- Job `web`: Node 22 or later, `npm ci --prefix app`, `npm run lint --prefix app`, `npm test --prefix app`.

No job needs network data or credentials.

### 3.5 The comment and docstring check

`tools/check_no_comments.py` exits non-zero and prints `path:line: message` for each finding:

- **Python:** `tokenize` finds every `COMMENT` token; allowed only if it is a shebang on line 1, matches `# type: ignore[<code>]`, or matches `# noqa: <CODE>`. `ast` flags any module, class or function body whose first statement is a bare string expression.
- **JavaScript, CSS, HTML, SQL:** a string-aware scanner (single, double and template strings, and regex literals in JS) flags `//`, `/* */`, `<!-- -->` and `--` comments outside strings.
- **TOML, YAML, Makefile, `.env.example`, `.gitignore`:** flags any `#` that starts a line or follows whitespace outside quotes.
- Skips `.venv`, `node_modules`, `var`, `docs`, lockfiles, and data fixtures (`*.json`, `*.jsonl`, `*.csv`, `*.txt`, `*.md`).

`ruff` `ERA001` stays enabled as a second guard.

### 3.6 Documentation

- Each package has a `README.md`: purpose, public entry points, how to run, how to test, and its data-flow in a few lines.
- Each package has a `DECISIONS.md`: every non-obvious choice (decision, options, choice, reason), every prior it hand-set, and any "Requests to bootstrap".
- The root `README.md` explains what Ripple is, the one-command start, the two modes (live and offline), data-source caveats, and that it is a research prototype and not investment advice.

### 3.7 Definition of done, common part

A package is done when: its acceptance tests pass; `make check` is green locally for the whole repo with the package in place; its README and DECISIONS are written; it has no comments or docstrings; and it has passed an **independent review** run by the coordinator (a separate reviewer agent) with all findings resolved.

---

## 4. Contracts

Bootstrap copies the blocks below verbatim into the named modules of `contracts/ripple_contracts/`. `CONTRACT_VERSION` changes only by a decision of the lead.

### 4.1 Conventions

| Topic | Convention |
|---|---|
| Returns and moves | **Percent points** as floats: `-7.5` means −7.5%. All are cumulative, market-adjusted (net of the regional market factor) since the shock |
| Exposures, probabilities, shares, confidences | **Fractions** in [0, 1]: `0.19` means 19% |
| Volatility | `*_annual` is an annualised fraction (`0.45`); `*_daily` is a daily fraction |
| Money | US dollars as floats |
| Time in a scenario | `t_hours`: calendar hours since the shock on the scenario clock (section 7.1), 0 to 720 |
| Timestamps | timezone-aware UTC `datetime`, ISO-8601 in JSON |
| Identifiers | `entity_id`: lowercase slug from section 6 (`nvda`, `tsmc`). `edge_id`: `"{src_id}>{dst_id}:{type}"`. `doc_id`: `"doc_" + sha256[:16]`. `claim_id` and `evidence_id`: `"clm_" + sha256(doc_id, span_start, span_end, slot_kind)[:16]`; an evidence item's ID equals its claim's ID. `run_id`: `"run_" + 12 hex`. `snapshot_id`: `"{run_id}:v{version}"` |
| Edge direction | The shock flows `src → dst`. `type` is **the role of `dst` relative to `src`**: `supplier` (dst sells to src), `customer` (dst buys from src), `rival` (dst competes with src) |
| Exposure meaning | `supplier` + `rev_share`: share of dst's revenue that comes from src. `customer` + `cogs_share`: share of dst's relevant purchases that come from src. `rival` + `overlap_score`: product-market overlap in [0, 1] |
| Slot IDs | `edge:{edge_id}:exposure`, `edge:{edge_id}:exists`, `edge:{edge_id}:sign`, `shock:priced_in`, `shock:magnitude`, `shock:analogues`, `player:{player_id}:policy` |
| Where the engine reads numbers | From `ScenarioSpec.slots` and `ScenarioSpec.params` only. `ScenarioSpec.edges` carry structure and provenance; their numeric fields are the knowledge-base values at build time and are not read during simulation |
| Models | All contracts models are immutable (`frozen`) and reject unknown fields. Change them with `model_copy(update=...)` |

**Distribution parameters (`Dist.params` keys by `kind`):** `point {value}`; `beta {mean, n_eff}` (α = mean·n_eff, β = (1−mean)·n_eff); `bernoulli {p}`; `normal {mu, sigma}`; `lognormal {median, sigma}`; `student_t {mu, sigma, df}`.

**Value IDs.** Every number the UI shows carries a value ID in a `data-vid` attribute. Grammar:

| Value ID | Meaning |
|---|---|
| `n:{entity_id}:e:{q}:{i}` | Effect quantile `q` ∈ `p05,p10,p25,p50,p75,p90,p95` at grid index `i` (or `final`) |
| `n:{entity_id}:t:{q}:{i}` | Total (effect plus normal noise) quantile `q` ∈ `p05,p10,p50,p90,p95` |
| `n:{entity_id}:d:{k}` | Share of the node's final effect median attributed to driver `k` (index into `NodeSeries.drivers`) |
| `n:{entity_id}:b:{i}` | Baseline 80% half-width at grid index `i` |
| `n:{entity_id}:mcap` | Market value used |
| `s:{slot_id}` | Mean of a slot's distribution (for example a revenue share) |
| `p:{player_id}:{action_id}` | Share of runs in which the player chose the action |
| `sc:{scenario_id}:p` | Scenario probability |
| `sc:{scenario_id}:hub` | Hub's final effect median within the scenario (`Scenario.hub_p50_final`) |

Text shown to users is a `TextTemplate`: `text` may contain `{{value_id}}` tokens and never literal figures derived from data; the UI substitutes formatted values. Template authors are code, never an LLM, in Phase 1.

### 4.2 `ripple_contracts/enums.py`

```python
from enum import StrEnum


class ShockClass(StrEnum):
    CUSTOMER_SPEND_CUT = "customer_spend_cut"
    KEY_PERSON_DEPARTURE = "key_person_departure"


class EdgeType(StrEnum):
    SUPPLIER = "supplier"
    CUSTOMER = "customer"
    RIVAL = "rival"


class ExposureKind(StrEnum):
    REV_SHARE = "rev_share"
    COGS_SHARE = "cogs_share"
    OVERLAP_SCORE = "overlap_score"


class ExposureBasis(StrEnum):
    DISCLOSED = "disclosed"
    DERIVED = "derived"
    CLASS_PRIOR = "class_prior"


class LagClass(StrEnum):
    IMMEDIATE = "immediate"
    NEXT_SESSION = "next_session"
    DRIFT = "drift"


class SourceTier(StrEnum):
    FILING = "filing"
    COMPANY_IR = "company_ir"
    VENDOR = "vendor"
    NEWS = "news"
    INFERENCE = "inference"
    HUMAN = "human"


class ReviewStatus(StrEnum):
    AUTO = "auto"
    HUMAN_VERIFIED = "human_verified"
    DISPUTED = "disputed"


class VerifierResult(StrEnum):
    EXACT = "exact"
    PARTIAL = "partial"
    FAILED = "failed"


class SlotKind(StrEnum):
    EDGE_EXPOSURE = "edge_exposure"
    EDGE_EXISTS = "edge_exists"
    EDGE_SIGN = "edge_sign"
    PRICED_IN = "priced_in"
    SHOCK_MAGNITUDE = "shock_magnitude"
    ANALOGUE_SET = "analogue_set"
    PLAYER_POLICY = "player_policy"


class SlotStatus(StrEnum):
    KB = "kb"
    OPEN = "open"
    RESEARCHING = "researching"
    FILLED = "filled"
    UNFILLED = "unfilled"


class DistKind(StrEnum):
    POINT = "point"
    BETA = "beta"
    BERNOULLI = "bernoulli"
    NORMAL = "normal"
    LOGNORMAL = "lognormal"
    STUDENT_T = "student_t"


class Stage(StrEnum):
    V0 = "v0"
    V1 = "v1"
    FINAL = "final"


class ResearchMode(StrEnum):
    LIVE = "live"
    OFFLINE = "offline"


class Calendar(StrEnum):
    US = "US"
    TW = "TW"
    KR = "KR"
    JP = "JP"


class RoleClass(StrEnum):
    CLOUD_BUYER = "cloud_buyer"
    DEVICE_MAKER = "device_maker"
    CHIP_DESIGNER = "chip_designer"
    FOUNDRY = "foundry"
    MEMORY = "memory"
    EQUIPMENT = "equipment"
    PACKAGING = "packaging"
    SERVER_MAKER = "server_maker"
    NETWORKING = "networking"
    POWER_COOLING = "power_cooling"
    COMPONENTS = "components"


class IvSource(StrEnum):
    PROXY_EWMA_REALISED = "proxy_ewma_realised"
    OPTIONS = "options"


class ParamSource(StrEnum):
    FITTED = "fitted"
    PRIOR = "prior"


class Onset(StrEnum):
    SUDDEN = "sudden"
    PLANNED = "planned"


class Successor(StrEnum):
    INSIDER = "insider"
    OUTSIDER = "outsider"
    UNNAMED = "unnamed"


class SeverityBucket(StrEnum):
    MILD = "mild"
    MODERATE = "moderate"
    SEVERE = "severe"


class PolicySource(StrEnum):
    BASE_RATE = "base_rate"
    BLEND = "blend"


class TimelineKind(StrEnum):
    SHOCK = "SHOCK"
    MARKET = "MARKET"
    AGENT = "AGENT"
    SIGNAL = "SIGNAL"


class GridKind(StrEnum):
    INTRADAY = "intraday"
    CLOSE = "close"


class TimingConfidence(StrEnum):
    FITTED = "fitted"
    PRIOR = "prior"


class AgentRole(StrEnum):
    STRUCTURER = "structurer"
    PLANNER = "planner"
    LINK_RESEARCHER = "link_researcher"
    ANALOGUE_RESEARCHER = "analogue_researcher"
    PLAYER_PROFILER = "player_profiler"
    EXTRACTOR = "extractor"


class AgentState(StrEnum):
    STARTED = "started"
    SEARCHING = "searching"
    READING = "reading"
    DONE = "done"
    STOPPED = "stopped"


class EdgeChange(StrEnum):
    CREATED = "created"
    CONFIRMED = "confirmed"
    REVISED = "revised"
    REJECTED = "rejected"


class DiffField(StrEnum):
    MEDIAN = "median"
    RANGE = "range"
    RANK = "rank"


class ClaimUnit(StrEnum):
    FRACTION = "fraction"
    USD = "usd"
    COUNT = "count"
    TEXT = "text"


class EventWindow(StrEnum):
    REACTION_1 = "reaction_1"
    DRIFT_2_21 = "drift_2_21"


class EventSeries(StrEnum):
    FIRM = "firm"
    THEME = "theme"
```

### 4.3 `ripple_contracts/models.py`

```python
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from ripple_contracts.enums import (
    AgentRole,
    AgentState,
    Calendar,
    ClaimUnit,
    DiffField,
    DistKind,
    EdgeChange,
    EdgeType,
    EventSeries,
    EventWindow,
    ExposureBasis,
    ExposureKind,
    GridKind,
    IvSource,
    LagClass,
    Onset,
    ParamSource,
    PolicySource,
    ResearchMode,
    ReviewStatus,
    RoleClass,
    SeverityBucket,
    ShockClass,
    SlotKind,
    SlotStatus,
    SourceTier,
    Stage,
    Successor,
    TimelineKind,
    TimingConfidence,
    VerifierResult,
)

CONTRACT_VERSION = "1.0.0"
PIPELINE_VERSION = "p1.0.0"

Fraction = Annotated[float, Field(ge=0.0, le=1.0)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Entity(Model):
    entity_id: str
    name: str
    short_name: str
    ticker: str
    yf_symbol: str
    alt_yf_symbol: str | None = None
    country: str
    calendar: Calendar
    currency: str
    role: str
    role_class: RoleClass
    is_hub: bool
    founder_led: bool = False
    cik: str | None = None
    aliases: list[str] = []


class MarketState(Model):
    entity_id: str
    as_of: date
    last_close: float
    mcap_usd: float | None
    vol_ewma_annual: float
    idio_vol_daily: float
    beta_market: float
    beta_theme: float
    implied_vol_annual: float
    iv_source: IvSource
    price_source: str


class Document(Model):
    doc_id: str
    url: str
    title: str
    publisher: str
    form_type: str | None = None
    tier: SourceTier
    published_at: date | None
    fetched_at: datetime
    sha256: str
    storage_path: str


class Claim(Model):
    claim_id: str
    doc_id: str
    span_start: int
    span_end: int
    quote: str
    slot_kind: SlotKind
    subject_id: str
    object_id: str | None = None
    value: float | None = None
    unit: ClaimUnit
    period: str | None = None
    extractor_model: str
    verifier_result: VerifierResult
    created_at: datetime


class Evidence(Model):
    evidence_id: str
    claim: Claim
    document: Document
    tier_weight: Fraction
    recency: Fraction
    match: Fraction
    origin_key: str
    score: Fraction


class Edge(Model):
    edge_id: str
    src_id: str
    dst_id: str
    type: EdgeType
    exposure_kind: ExposureKind
    exposure_basis: ExposureBasis
    exposure_mean: Fraction
    exposure_n_eff: float = Field(gt=0.0)
    p_exists: Fraction
    sign_prior: Fraction
    lag_class: LagClass
    period: str
    confidence: Fraction
    tier: SourceTier
    review_status: ReviewStatus = ReviewStatus.AUTO
    inferred: bool
    derivation: str | None = None
    valid_from: date
    valid_to: date | None = None
    recorded_at: datetime
    superseded_at: datetime | None = None
    pipeline_version: str
    evidence_ids: list[str] = []


class Dist(Model):
    kind: DistKind
    params: dict[str, float]


class ModelParam(Model):
    name: str
    dist: Dist
    source: ParamSource
    n_obs: int = 0
    note: str
    pipeline_version: str


class EventReaction(Model):
    window: EventWindow
    series: EventSeries
    car_pct: float
    z: float
    sigma_daily: float


class EventRecord(Model):
    event_id: str
    shock_class: ShockClass
    entity_id: str | None
    yf_symbol: str
    name: str
    event_date: date
    features: dict[str, str]
    magnitude: float | None = None
    source_url: str
    quote: str
    reactions: list[EventReaction] = []


class AnalogueSet(Model):
    event_ids: list[str]


class ActionDef(Model):
    action_id: Literal["hold", "trim", "counter"]
    label: str
    description: str


class PolicyRow(Model):
    bucket: SeverityBucket
    probs: list[Fraction] = Field(min_length=3, max_length=3)
    rationale: str
    precedent: str


class PolicyTable(Model):
    player_id: str
    action_ids: list[str] = Field(min_length=3, max_length=3)
    rows: list[PolicyRow] = Field(min_length=3, max_length=3)
    source: PolicySource
    blend_lambda: Fraction


class Player(Model):
    player_id: str
    name: str
    who: str
    member_ids: list[str]
    sees: str
    actions: list[ActionDef] = Field(min_length=3, max_length=3)
    decision_t_hours: float


class Slot(Model):
    slot_id: str
    kind: SlotKind
    subject_id: str
    label: str
    dist: Dist | None = None
    analogues: AnalogueSet | None = None
    policy: PolicyTable | None = None
    confidence: Fraction
    n_eff: float
    status: SlotStatus
    evidence_ids: list[str] = []
    age_days: int | None = None
    voi: Fraction | None = None
    owner: str | None = None


class AssumptionOption(Model):
    value: str
    label: str


class Assumption(Model):
    key: str
    label: str
    options: list[AssumptionOption]
    value: str


class Shock(Model):
    shock_id: str
    shock_class: ShockClass
    target_id: str
    question: str
    title: str
    category: str
    onset: Onset
    successor: Successor | None = None
    magnitude: Fraction | None = None
    horizon_days: int = 30
    priced_in_prior: Fraction
    features: dict[str, str]
    assumptions: list[Assumption]
    as_of: date


class GridPoint(Model):
    i: int
    t_hours: float
    kind: GridKind
    us_sessions: int
    label: str | None = None


class SpecNode(Model):
    entity: Entity
    state: MarketState
    hop: int
    via_id: str | None
    lag_class: LagClass
    onset_hours: float


class ScenarioSpec(Model):
    spec_id: str
    spec_version: int
    run_id: str
    shock: Shock
    nodes: list[SpecNode]
    edges: list[Edge]
    slots: list[Slot]
    params: list[ModelParam]
    events: list[EventRecord]
    players: list[Player]
    grid: list[GridPoint]
    pipeline_version: str
    created_at: datetime
    input_hash: str


class TextTemplate(Model):
    text: str
    refs: list[str] = []


class QuantileSeries(Model):
    p05: list[float]
    p10: list[float]
    p25: list[float]
    p50: list[float]
    p75: list[float]
    p90: list[float]
    p95: list[float]


class Band(Model):
    p05: list[float]
    p10: list[float]
    p50: list[float]
    p90: list[float]
    p95: list[float]


class Baseline(Model):
    source: IvSource
    label: str
    implied_vol_annual: float
    half_width_80: list[float]


class Driver(Model):
    slot_id: str | None
    label: str
    share: Fraction
    evidence_ids: list[str] = []


class NodeSeries(Model):
    entity_id: str
    name: str
    short_name: str
    ticker: str
    role: str
    hop: int
    via_id: str | None
    lag_class: LagClass
    onset_hours: float
    timing_confidence: TimingConfidence
    effect: QuantileSeries
    total: Band
    baseline: Baseline
    sigma_units_final: float
    prob_down: Fraction
    confidence: Fraction
    confidence_level: Literal[1, 2, 3]
    mcap_usd: float | None
    rank: int
    rank_prev: int | None = None
    drivers: list[Driver]
    why: TextTemplate
    watch: TextTemplate
    flags: list[str] = []


class ActionShare(Model):
    action_id: str
    label: str
    share: Fraction


class PlayerMove(Model):
    t_hours: float
    text: TextTemplate


class PlayerResult(Model):
    player: Player
    policy: PolicyTable
    histogram: list[ActionShare]
    moves: list[PlayerMove]


class Scenario(Model):
    scenario_id: str
    label: str
    action_id: str
    probability: Fraction
    hub_p50_final: float
    node_p50_final: dict[str, float]


class TimelineEvent(Model):
    t_hours: float
    kind: TimelineKind
    text: TextTemplate
    entity_id: str | None = None
    player_id: str | None = None


class Chapter(Model):
    a_hours: float
    b_hours: float
    tag: str
    text: TextTemplate


class SnapshotMeta(Model):
    title: str
    category: str
    horizon_days: int
    clock_label: str
    n_sources: int
    research_mode: ResearchMode
    unfilled_slot_ids: list[str] = []
    flags: list[str] = []


class Snapshot(Model):
    snapshot_id: str
    run_id: str
    version: int
    stage: Stage
    preliminary: bool
    created_at: datetime
    n_runs: int
    seed: int
    spec_id: str
    spec_hash: str
    pipeline_version: str
    engine_version: str
    contract_version: str
    hub_id: str
    meta: SnapshotMeta
    grid: list[GridPoint]
    nodes: list[NodeSeries]
    players: list[PlayerResult]
    scenarios: list[Scenario]
    timeline: list[TimelineEvent]
    chapters: list[Chapter]


class EvidenceRef(Model):
    evidence_id: str
    quote: str
    url: str
    title: str
    tier: SourceTier
    published_at: date | None


class ValueProvenance(Model):
    value_id: str
    value: float
    unit: Literal["pct", "fraction", "usd"]
    description: str
    drivers: list[Driver]
    evidence: list[EvidenceRef]
    params: list[ModelParam]


class LedgerNode(Model):
    entity_id: str
    us_sessions: int
    total_p05: float
    total_p10: float
    total_p50: float
    total_p90: float
    total_p95: float
    effect_p50: float


class LedgerEntry(Model):
    ledger_id: str
    seq: int
    created_at: datetime
    run_id: str
    snapshot_id: str
    question: str
    pipeline_version: str
    engine_version: str
    model_ids: dict[str, str]
    model_cutoffs: dict[str, str]
    research_mode: ResearchMode
    spec_hash: str
    seed: int
    nodes: list[LedgerNode]
    branch_probs: dict[str, float]
    resolution_rule: str
    prev_hash: str
    entry_hash: str


class Budget(Model):
    cost_cap_usd: float
    max_agents: int
    max_searches_per_agent: int
    round_deadline_s: float
    max_rounds: int


class RunRequest(Model):
    run_id: str
    question: str
    parent_run_id: str | None = None
    assumption_overrides: dict[str, str] = {}


class RunSummary(Model):
    run_id: str
    question: str
    title: str
    status: Literal["running", "done", "error"]
    stage: Stage | None
    n_runs: int | None
    created_at: datetime
    research_mode: ResearchMode


class SlotStatusItem(Model):
    slot_id: str
    kind: SlotKind
    label: str
    status: SlotStatus
    confidence: Fraction
    voi: Fraction | None
    owner: str | None
    evidence_count: int


class DiffItem(Model):
    entity_id: str
    field: DiffField
    before: float
    after: float
    cause_slot_id: str | None
    cause: TextTemplate


class RunStarted(Model):
    type: Literal["run.started"] = "run.started"
    question: str
    mode: ResearchMode
    parent_run_id: str | None
    budget: Budget


class ShockParsed(Model):
    type: Literal["shock.parsed"] = "shock.parsed"
    shock: Shock
    notes: list[str] = []


class SlotStatusChanged(Model):
    type: Literal["slot.status"] = "slot.status"
    slots: list[SlotStatusItem]


class AgentStatus(Model):
    type: Literal["agent.status"] = "agent.status"
    agent_id: str
    role: AgentRole
    state: AgentState
    round: int
    detail: str
    slot_ids: list[str] = []
    searches_used: int = 0
    cost_usd: float = 0.0


class EvidenceAdded(Model):
    type: Literal["evidence.added"] = "evidence.added"
    slot_id: str
    evidence: Evidence
    accepted: bool
    reason: str | None = None


class EdgeUpdated(Model):
    type: Literal["edge.updated"] = "edge.updated"
    edge: Edge
    change: EdgeChange
    previous_exposure_mean: float | None = None


class PlayerPolicyFilled(Model):
    type: Literal["player.policy"] = "player.policy"
    player_id: str
    policy: PolicyTable


class SimSnapshot(Model):
    type: Literal["sim.snapshot"] = "sim.snapshot"
    snapshot: Snapshot


class SimDiff(Model):
    type: Literal["sim.diff"] = "sim.diff"
    from_version: int
    to_version: int
    changes: list[DiffItem]


class NarrativeDelta(Model):
    type: Literal["narrative.delta"] = "narrative.delta"
    text: TextTemplate


class RunError(Model):
    type: Literal["run.error"] = "run.error"
    code: str
    message: str
    recoverable: bool


class RunDone(Model):
    type: Literal["run.done"] = "run.done"
    final_version: int
    ledger_id: str | None
    cost_usd: float
    duration_s: float
    searches: int
    unfilled_slot_ids: list[str]


EventPayload = Annotated[
    RunStarted
    | ShockParsed
    | SlotStatusChanged
    | AgentStatus
    | EvidenceAdded
    | EdgeUpdated
    | PlayerPolicyFilled
    | SimSnapshot
    | SimDiff
    | NarrativeDelta
    | RunError
    | RunDone,
    Field(discriminator="type"),
]


class RunEvent(Model):
    run_id: str
    seq: int
    ts: datetime
    event: EventPayload


class Bar(Model):
    symbol: str
    day: date
    close: float
    adj_close: float
    volume: float


class ImpliedVol(Model):
    symbol: str
    as_of: date
    value_annual: float
    source: IvSource


class FilingHit(Model):
    url: str
    title: str
    form_type: str
    cik: str
    filed_at: date
    snippet: str


class Subgraph(Model):
    entities: list[Entity]
    edges: list[Edge]
    hops: dict[str, int]
```

### 4.4 `ripple_contracts/protocols.py`

```python
from collections.abc import AsyncIterator
from datetime import date
from typing import Protocol

from ripple_contracts.enums import ShockClass, Stage
from ripple_contracts.models import (
    Bar,
    Claim,
    DiffItem,
    Document,
    Edge,
    Entity,
    EventRecord,
    Evidence,
    FilingHit,
    ImpliedVol,
    LedgerEntry,
    MarketState,
    ModelParam,
    RunEvent,
    RunRequest,
    ScenarioSpec,
    Shock,
    Slot,
    Snapshot,
    Subgraph,
    ValueProvenance,
)


class KnowledgeBase(Protocol):
    def list_entities(self) -> list[Entity]: ...
    def get_entity(self, entity_id: str) -> Entity: ...
    def resolve_entity(self, text: str) -> list[Entity]: ...
    def neighbourhood(self, entity_id: str, hops: int, as_of: date | None = None) -> Subgraph: ...
    def edges_between(self, entity_ids: list[str], as_of: date | None = None) -> list[Edge]: ...
    def market_state(self, entity_ids: list[str]) -> list[MarketState]: ...
    def theme_vol_daily(self) -> float: ...
    def events(self, shock_class: ShockClass) -> list[EventRecord]: ...
    def add_event(self, event: EventRecord) -> EventRecord: ...
    def model_params(self) -> list[ModelParam]: ...
    def evidence(self, evidence_ids: list[str]) -> list[Evidence]: ...
    def document(self, doc_id: str) -> Document: ...
    def document_text(self, doc_id: str) -> str: ...
    def add_document(self, document: Document, text: str) -> Document: ...
    def add_claim(self, claim: Claim) -> Claim: ...
    def upsert_edge(self, edge: Edge) -> Edge: ...
    def save_spec(self, spec: ScenarioSpec) -> None: ...
    def load_spec(self, run_id: str, spec_version: int | None = None) -> ScenarioSpec: ...
    def save_snapshot(self, snapshot: Snapshot) -> None: ...
    def load_snapshot(self, run_id: str, version: int | None = None) -> Snapshot: ...
    def ledger_append(self, entry: LedgerEntry) -> LedgerEntry: ...
    def ledger_entries(self, limit: int) -> list[LedgerEntry]: ...
    def ledger_verify(self) -> bool: ...


class MarketDataSource(Protocol):
    name: str

    def daily_bars(self, symbols: list[str], start: date, end: date) -> list[Bar]: ...
    def implied_vol(self, symbol: str, as_of: date) -> ImpliedVol: ...
    def market_cap_usd(self, symbol: str) -> float | None: ...


class FilingSource(Protocol):
    async def search(
        self, query: str, forms: list[str], ciks: list[str], limit: int
    ) -> list[FilingHit]: ...
    async def fetch(self, url: str) -> tuple[Document, str]: ...


class Engine(Protocol):
    version: str

    def build_spec(self, shock: Shock, kb: KnowledgeBase, run_id: str) -> ScenarioSpec: ...
    def coverage(self, spec: ScenarioSpec) -> list[Slot]: ...
    def simulate(
        self,
        spec: ScenarioSpec,
        stage: Stage,
        version: int,
        n_runs: int,
        previous: Snapshot | None = None,
    ) -> Snapshot: ...
    def diff(
        self,
        previous_spec: ScenarioSpec,
        previous: Snapshot,
        current_spec: ScenarioSpec,
        current: Snapshot,
    ) -> list[DiffItem]: ...
    def provenance(
        self, spec: ScenarioSpec, snapshot: Snapshot, value_id: str, kb: KnowledgeBase
    ) -> ValueProvenance: ...


class Orchestrator(Protocol):
    def run(self, request: RunRequest) -> AsyncIterator[RunEvent]: ...
```

`Engine.diff` takes each snapshot together with the spec that produced it (DECISIONS P17). It is a pure function of its four arguments: an engine keeps no memory of earlier calls, so a new process, or a different engine instance, returns the same items. It raises `ValidationFailed` when `previous.spec_hash != previous_spec.input_hash` or `current.spec_hash != current_spec.input_hash`. The caller already holds both specs (the orchestrator built them) or loads them with `kb.load_spec`.

### 4.5 `ripple_contracts/settings.py`

```python
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="RIPPLE_", env_file=".env", env_ignore_empty=True, extra="ignore"
    )

    db_path: Path = Path("var/ripple.db")
    docs_dir: Path = Path("var/docs")
    host: str = "127.0.0.1"
    port: int = 8787
    research_mode: Literal["auto", "live", "offline"] = "auto"
    replay_speed: float = 1.0
    record_fixture_dir: Path | None = None
    cost_cap_usd: float = 5.0
    sec_user_agent: str = "Ripple research prototype contact@example.com"
    sec_max_rps: float = 8.0
    price_start: str = "2019-01-01"
    log_level: str = "INFO"
    log_format: Literal["json", "console"] = "console"
    use_fakes: bool = False
    v0_runs: int = 2000
    final_runs: int = 10000
```

`research_mode = "auto"` resolves to `live` when `ANTHROPIC_API_KEY` or `ANTHROPIC_AUTH_TOKEN` is present in the environment and to `offline` otherwise. The Anthropic SDK reads its own credentials; Ripple code never reads, logs or stores them.

### 4.6 `ripple_contracts/errors.py`, `hashing.py`, `grid.py`, `testing/`

- `errors.py`: `class RippleError(Exception)` and subclasses `NotFoundError`, `ValidationFailed`, `ExternalSourceError`, `BudgetExceeded`.
- `hashing.py`: `canonical_json(model) -> str` (sorted keys, no whitespace, floats via `repr`) and `content_hash(model, exclude: set[str]) -> str` (sha256 hex). `ScenarioSpec.input_hash` is `content_hash(spec, {"spec_id", "run_id", "created_at", "input_hash"})`.
- `grid.py`: `scenario_grid() -> list[GridPoint]` returning the fixed grid of section 7.1.
- `testing/mini_kb.json`: a 13-company knowledge base mirroring the mock's companies (hub `nvda`), with about 16 edges, synthetic market states, six synthetic events per shock class and default model parameters. Every number in it is synthetic and the file says so in a top-level `"synthetic": true` field.
- `testing/in_memory_kb.py`: `InMemoryKB`, a full `KnowledgeBase` implementation over that JSON (writes stay in memory).
- `testing/fake_engine.py`: `FakeEngine`, an `Engine` that returns contract-valid, deterministic snapshots from simple closed-form numbers (effect p50 proportional to exposure, bands widen as confidence falls). It lets research and app run before the real engine lands.
- `testing/fake_filings.py`: `FakeFilingSource` serving documents from a directory of text files.
- `testing/factories.py`: `make_shock(...)`, `make_spec(...)`, `make_snapshot(...)` for tests.

### 4.7 Example `Snapshot` (abridged: two nodes, three grid points)

```json
{
  "snapshot_id": "run_3f9a1c0b7d2e:v2",
  "run_id": "run_3f9a1c0b7d2e",
  "version": 2,
  "stage": "final",
  "preliminary": false,
  "created_at": "2026-12-04T18:31:07Z",
  "n_runs": 10000,
  "seed": 8123450917,
  "spec_id": "run_3f9a1c0b7d2e:s2",
  "spec_hash": "b1946ac92492d2347c6235b4d2611184",
  "pipeline_version": "p1.0.0",
  "engine_version": "0.1.0",
  "contract_version": "1.0.0",
  "hub_id": "nvda",
  "meta": {
    "title": "What if Nvidia's CEO left?",
    "category": "Leadership shocks",
    "horizon_days": 30,
    "clock_label": "Monday's close",
    "n_sources": 14,
    "research_mode": "offline",
    "unfilled_slot_ids": ["edge:nvda>meta:customer:exposure"],
    "flags": []
  },
  "grid": [
    {"i": 0, "t_hours": 0.0, "kind": "intraday", "us_sessions": 0, "label": "Now"},
    {"i": 1, "t_hours": 23.5, "kind": "close", "us_sessions": 1, "label": "Day 1"},
    {"i": 2, "t_hours": 720.0, "kind": "close", "us_sessions": 21, "label": "Day 30"}
  ],
  "nodes": [
    {
      "entity_id": "nvda", "name": "Nvidia", "short_name": "Nvidia", "ticker": "NVDA",
      "role": "The shock", "hop": 0, "via_id": null,
      "lag_class": "immediate", "onset_hours": 0.0, "timing_confidence": "prior",
      "effect": {
        "p05": [0.0, -14.2, -17.9], "p10": [0.0, -11.6, -14.8], "p25": [0.0, -8.3, -10.4],
        "p50": [0.0, -5.9, -7.1], "p75": [0.0, -3.4, -3.6], "p90": [0.0, -1.2, -0.4],
        "p95": [0.0, 0.3, 1.7]
      },
      "total": {"p05": [0.0, -15.9, -27.3], "p10": [0.0, -12.4, -21.0], "p50": [0.0, -6.2, -7.0], "p90": [0.0, 0.1, 7.2], "p95": [0.0, 3.6, 13.5]},
      "baseline": {
        "source": "proxy_ewma_realised", "label": "Usual range (volatility proxy)",
        "implied_vol_annual": 0.42, "half_width_80": [0.0, 3.4, 15.5]
      },
      "sigma_units_final": -0.59, "prob_down": 0.91,
      "confidence": 0.71, "confidence_level": 2, "mcap_usd": 3380000000000.0,
      "rank": 0, "rank_prev": 0,
      "drivers": [
        {"slot_id": "shock:analogues", "label": "Past sudden CEO exits", "share": 0.78, "evidence_ids": ["clm_9c1e77aa01b2c3d4"]},
        {"slot_id": "player:peer_buyers:policy", "label": "Cloud buyers' response", "share": 0.22, "evidence_ids": []}
      ],
      "why": {"text": "The shock starts here. Past sudden exits at comparable companies set the size of the first move.", "refs": []},
      "watch": {"text": "Who the board names, and how fast.", "refs": []},
      "flags": []
    },
    {
      "entity_id": "tsmc", "name": "Taiwan Semiconductor Manufacturing", "short_name": "TSMC", "ticker": "TSM",
      "role": "Makes Nvidia's chips", "hop": 1, "via_id": "nvda",
      "lag_class": "immediate", "onset_hours": 0.05, "timing_confidence": "prior",
      "effect": {
        "p05": [0.0, -4.1, -5.6], "p10": [0.0, -3.3, -4.5], "p25": [0.0, -2.2, -3.0],
        "p50": [0.0, -1.4, -1.9], "p75": [0.0, -0.8, -1.0], "p90": [0.0, -0.3, -0.2],
        "p95": [0.0, 0.0, 0.3]
      },
      "total": {"p05": [0.0, -6.4, -19.0], "p10": [0.0, -4.6, -12.9], "p50": [0.0, -1.6, -2.1], "p90": [0.0, 1.5, 8.7], "p95": [0.0, 3.3, 14.8]},
      "baseline": {
        "source": "proxy_ewma_realised", "label": "Usual range (volatility proxy)",
        "implied_vol_annual": 0.31, "half_width_80": [0.0, 2.5, 11.5]
      },
      "sigma_units_final": -0.21, "prob_down": 0.93,
      "confidence": 0.86, "confidence_level": 3, "mcap_usd": 1860000000000.0,
      "rank": 1, "rank_prev": 2,
      "drivers": [
        {"slot_id": "edge:nvda>tsmc:supplier:exposure", "label": "Share of TSMC sales from Nvidia", "share": 0.64, "evidence_ids": ["clm_4be02d6f7a8899c0"]},
        {"slot_id": null, "label": "Whole AI-chip trade moving together", "share": 0.36, "evidence_ids": []}
      ],
      "why": {"text": "Manufactures Nvidia's chips. About {{s:edge:nvda>tsmc:supplier:exposure}} of its sales come from Nvidia.", "refs": ["s:edge:nvda>tsmc:supplier:exposure"]},
      "watch": {"text": "Its monthly sales report.", "refs": []},
      "flags": []
    }
  ],
  "players": [
    {
      "player": {
        "player_id": "peer_buyers", "name": "Cloud buyers", "who": "Microsoft, Alphabet, Amazon, Meta",
        "member_ids": ["msft", "googl", "amzn", "meta"],
        "sees": "Risk to the chip supply their AI plans depend on.",
        "actions": [
          {"action_id": "hold", "label": "Keep orders steady", "description": "No change to orders."},
          {"action_id": "trim", "label": "Slow some orders", "description": "Defer about a tenth of orders."},
          {"action_id": "counter", "label": "Move orders to rivals", "description": "Shift about a tenth of orders to other chip makers."}
        ],
        "decision_t_hours": 48.0
      },
      "policy": {
        "player_id": "peer_buyers", "action_ids": ["hold", "trim", "counter"],
        "rows": [
          {"bucket": "mild", "probs": [0.85, 0.10, 0.05], "rationale": "Orders are committed quarters ahead.", "precedent": "Base rate"},
          {"bucket": "moderate", "probs": [0.70, 0.19, 0.11], "rationale": "Some buyers hedge supply risk.", "precedent": "Base rate"},
          {"bucket": "severe", "probs": [0.50, 0.30, 0.20], "rationale": "A long vacuum invites second sourcing.", "precedent": "Base rate"}
        ],
        "source": "blend", "blend_lambda": 0.5
      },
      "histogram": [
        {"action_id": "hold", "label": "Keep orders steady", "share": 0.71},
        {"action_id": "trim", "label": "Slow some orders", "share": 0.18},
        {"action_id": "counter", "label": "Move orders to rivals", "share": 0.11}
      ],
      "moves": [
        {"t_hours": 17.0, "text": {"text": "Checking how exposed they are", "refs": []}},
        {"t_hours": 48.0, "text": {"text": "Keep orders steady in {{p:peer_buyers:hold}} of runs", "refs": ["p:peer_buyers:hold"]}}
      ]
    }
  ],
  "scenarios": [
    {"scenario_id": "hold", "label": "Buyers keep orders steady", "action_id": "hold", "probability": 0.71, "hub_p50_final": -6.2, "node_p50_final": {"nvda": -6.2, "tsmc": -1.6}},
    {"scenario_id": "trim", "label": "Buyers slow some orders", "action_id": "trim", "probability": 0.18, "hub_p50_final": -9.0, "node_p50_final": {"nvda": -9.0, "tsmc": -2.6}},
    {"scenario_id": "counter", "label": "Buyers move orders to rivals", "action_id": "counter", "probability": 0.11, "hub_p50_final": -10.1, "node_p50_final": {"nvda": -10.1, "tsmc": -2.4}}
  ],
  "timeline": [
    {"t_hours": 0.0, "kind": "SHOCK", "text": {"text": "Nvidia announces its CEO is leaving, just after the market closes.", "refs": []}, "entity_id": "nvda", "player_id": null},
    {"t_hours": 48.0, "kind": "AGENT", "text": {"text": "Cloud buyers decide: keep orders steady in {{p:peer_buyers:hold}} of runs.", "refs": ["p:peer_buyers:hold"]}, "entity_id": null, "player_id": "peer_buyers"}
  ],
  "chapters": [
    {"a_hours": 0.0, "b_hours": 0.25, "tag": "The news", "text": {"text": "<b>Nvidia announces its CEO is leaving.</b> The market has just closed, so the first reaction comes in after-hours trading.", "refs": []}},
    {"a_hours": 0.25, "b_hours": 720.01, "tag": "After hours", "text": {"text": "<b>Nvidia falls in late trading.</b>", "refs": []}}
  ]
}
```

Figures in this example are illustrative of shape only.

### 4.8 SSE wire format

One SSE message per `RunEvent`:

```
id: 17
event: sim.snapshot
data: {"run_id":"run_3f9a1c0b7d2e","seq":17,"ts":"2026-12-04T18:31:07Z","event":{"type":"sim.snapshot","snapshot":{...}}}

```

`id` is `seq` (starting at 1, gapless per run). `event` is `event.type`. `data` is the `RunEvent` JSON on one line. The server sends a heartbeat as `event: ping` with `data: {}` every 15 seconds. The stream closes after `run.done` or a non-recoverable `run.error`.

| `event.type` | When | Payload model | UI reaction |
|---|---|---|---|
| `run.started` | First event | `RunStarted` | Recent list gains a live row |
| `shock.parsed` | Within 3 s | `ShockParsed` | Title, breadcrumb, assumption controls |
| `slot.status` | After each coverage pass and on each slot change | `SlotStatusChanged` | Network edge styles (solid, dashed, pulsing); research log counts |
| `agent.status` | Agent start, tool use, stop | `AgentStatus` | Research log row |
| `evidence.added` | Each verified or rejected claim | `EvidenceAdded` | Research log row with source link; "Built from N sources" |
| `edge.updated` | A slot fill changes an edge | `EdgeUpdated` | Edge style; toast if exposure moved |
| `player.policy` | Policy table filled | `PlayerPolicyFilled` | Player row leaves "Waiting" |
| `sim.snapshot` | v0, v1, final | `SimSnapshot` | Whole view re-renders, playhead kept |
| `sim.diff` | Right after each snapshot except v0 | `SimDiff` | Toast and research log entry "what changed and why"; rank-change markers |
| `narrative.delta` | Reserved; not emitted in Phase 1 | `NarrativeDelta` | Ignored |
| `run.error` | Any failure | `RunError` | Toast; row marked failed if not recoverable |
| `run.done` | Last event | `RunDone` | Live dot turns idle; "Preliminary" badge removed |

---

## 5. Knowledge-base schema

SQLite, WAL mode, foreign keys on. Dates and timestamps are ISO-8601 text; booleans are 0 or 1; JSON is text. Builder A copies this DDL verbatim into `data/ripple_data/schema.sql`. Tables `run` and `run_event` are written only by the app; everything else only through `KnowledgeBase`.

```sql
CREATE TABLE IF NOT EXISTS entity (
  entity_id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  short_name TEXT NOT NULL,
  ticker TEXT NOT NULL,
  yf_symbol TEXT NOT NULL UNIQUE,
  alt_yf_symbol TEXT,
  country TEXT NOT NULL,
  calendar TEXT NOT NULL,
  currency TEXT NOT NULL,
  role TEXT NOT NULL,
  role_class TEXT NOT NULL,
  is_hub INTEGER NOT NULL,
  founder_led INTEGER NOT NULL DEFAULT 0,
  cik TEXT,
  aliases_json TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS document (
  doc_id TEXT PRIMARY KEY,
  url TEXT NOT NULL,
  title TEXT NOT NULL,
  publisher TEXT NOT NULL,
  form_type TEXT,
  tier TEXT NOT NULL,
  published_at TEXT,
  fetched_at TEXT NOT NULL,
  sha256 TEXT NOT NULL UNIQUE,
  storage_path TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fetch_cache (
  url TEXT PRIMARY KEY,
  doc_id TEXT NOT NULL REFERENCES document(doc_id),
  fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS claim (
  claim_id TEXT PRIMARY KEY,
  doc_id TEXT NOT NULL REFERENCES document(doc_id),
  span_start INTEGER NOT NULL,
  span_end INTEGER NOT NULL,
  quote TEXT NOT NULL,
  slot_kind TEXT NOT NULL,
  subject_id TEXT NOT NULL,
  object_id TEXT,
  value REAL,
  unit TEXT NOT NULL,
  period TEXT,
  extractor_model TEXT NOT NULL,
  verifier_result TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS edge (
  edge_version_id INTEGER PRIMARY KEY AUTOINCREMENT,
  edge_id TEXT NOT NULL,
  src_id TEXT NOT NULL REFERENCES entity(entity_id),
  dst_id TEXT NOT NULL REFERENCES entity(entity_id),
  type TEXT NOT NULL,
  exposure_kind TEXT NOT NULL,
  exposure_basis TEXT NOT NULL,
  exposure_mean REAL NOT NULL,
  exposure_n_eff REAL NOT NULL,
  p_exists REAL NOT NULL,
  sign_prior REAL NOT NULL,
  lag_class TEXT NOT NULL,
  period TEXT NOT NULL,
  confidence REAL NOT NULL,
  tier TEXT NOT NULL,
  review_status TEXT NOT NULL DEFAULT 'auto',
  inferred INTEGER NOT NULL,
  derivation TEXT,
  valid_from TEXT NOT NULL,
  valid_to TEXT,
  recorded_at TEXT NOT NULL,
  superseded_at TEXT,
  pipeline_version TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS edge_current ON edge (edge_id, superseded_at);
CREATE INDEX IF NOT EXISTS edge_src ON edge (src_id);
CREATE INDEX IF NOT EXISTS edge_dst ON edge (dst_id);

CREATE TABLE IF NOT EXISTS edge_evidence (
  edge_version_id INTEGER NOT NULL REFERENCES edge(edge_version_id),
  claim_id TEXT NOT NULL REFERENCES claim(claim_id),
  weight REAL NOT NULL,
  PRIMARY KEY (edge_version_id, claim_id)
);

CREATE TABLE IF NOT EXISTS price_bar (
  symbol TEXT NOT NULL,
  day TEXT NOT NULL,
  close REAL NOT NULL,
  adj_close REAL NOT NULL,
  volume REAL NOT NULL,
  source TEXT NOT NULL,
  PRIMARY KEY (symbol, day)
);

CREATE TABLE IF NOT EXISTS market_state (
  entity_id TEXT NOT NULL REFERENCES entity(entity_id),
  as_of TEXT NOT NULL,
  last_close REAL NOT NULL,
  mcap_usd REAL,
  vol_ewma_annual REAL NOT NULL,
  idio_vol_daily REAL NOT NULL,
  beta_market REAL NOT NULL,
  beta_theme REAL NOT NULL,
  implied_vol_annual REAL NOT NULL,
  iv_source TEXT NOT NULL,
  price_source TEXT NOT NULL,
  PRIMARY KEY (entity_id, as_of)
);

CREATE TABLE IF NOT EXISTS event (
  event_id TEXT PRIMARY KEY,
  shock_class TEXT NOT NULL,
  entity_id TEXT,
  yf_symbol TEXT NOT NULL,
  name TEXT NOT NULL,
  event_date TEXT NOT NULL,
  features_json TEXT NOT NULL,
  magnitude REAL,
  source_url TEXT NOT NULL,
  quote TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS event_reaction (
  event_id TEXT NOT NULL REFERENCES event(event_id),
  window_name TEXT NOT NULL,
  series TEXT NOT NULL,
  car_pct REAL NOT NULL,
  z REAL NOT NULL,
  sigma_daily REAL NOT NULL,
  PRIMARY KEY (event_id, window_name, series)
);

CREATE TABLE IF NOT EXISTS model_param (
  name TEXT NOT NULL,
  pipeline_version TEXT NOT NULL,
  dist_kind TEXT NOT NULL,
  params_json TEXT NOT NULL,
  source TEXT NOT NULL,
  n_obs INTEGER NOT NULL DEFAULT 0,
  note TEXT NOT NULL,
  fitted_at TEXT NOT NULL,
  PRIMARY KEY (name, pipeline_version)
);

CREATE TABLE IF NOT EXISTS spec_version (
  run_id TEXT NOT NULL,
  spec_version INTEGER NOT NULL,
  spec_hash TEXT NOT NULL,
  spec_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (run_id, spec_version)
);

CREATE TABLE IF NOT EXISTS snapshot (
  run_id TEXT NOT NULL,
  version INTEGER NOT NULL,
  stage TEXT NOT NULL,
  snapshot_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (run_id, version)
);

CREATE TABLE IF NOT EXISTS forecast_ledger (
  seq INTEGER PRIMARY KEY,
  ledger_id TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL,
  run_id TEXT NOT NULL,
  snapshot_id TEXT NOT NULL,
  entry_json TEXT NOT NULL,
  prev_hash TEXT NOT NULL,
  entry_hash TEXT NOT NULL UNIQUE
);

CREATE TRIGGER IF NOT EXISTS forecast_ledger_no_update
BEFORE UPDATE ON forecast_ledger
BEGIN
  SELECT RAISE(ABORT, 'forecast_ledger is append-only');
END;

CREATE TRIGGER IF NOT EXISTS forecast_ledger_no_delete
BEFORE DELETE ON forecast_ledger
BEGIN
  SELECT RAISE(ABORT, 'forecast_ledger is append-only');
END;

CREATE TABLE IF NOT EXISTS query_ledger (
  run_id TEXT NOT NULL,
  query_norm TEXT NOT NULL,
  agent_id TEXT NOT NULL,
  result_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  PRIMARY KEY (run_id, query_norm)
);

CREATE TABLE IF NOT EXISTS run (
  run_id TEXT PRIMARY KEY,
  question TEXT NOT NULL,
  title TEXT NOT NULL,
  status TEXT NOT NULL,
  stage TEXT,
  n_runs INTEGER,
  research_mode TEXT NOT NULL,
  parent_run_id TEXT,
  created_at TEXT NOT NULL,
  finished_at TEXT,
  cost_usd REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS run_event (
  run_id TEXT NOT NULL REFERENCES run(run_id),
  seq INTEGER NOT NULL,
  ts TEXT NOT NULL,
  type TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  PRIMARY KEY (run_id, seq)
);
```

**Bitemporal rules for `edge`.** `valid_from` and `valid_to` say when the relationship held in the world (the fiscal period the evidence covers). `recorded_at` and `superseded_at` say when the knowledge base believed it. An edge is never updated in place: `upsert_edge` sets `superseded_at = now` on the current version and inserts a new row. The current graph is `superseded_at IS NULL`. The graph as known on date K and true on date D is `recorded_at <= K AND (superseded_at IS NULL OR superseded_at > K) AND valid_from <= D AND (valid_to IS NULL OR valid_to > D)`. `neighbourhood(..., as_of=D)` uses K = D.

**Ledger hash chain.** `entry_hash = sha256(prev_hash + canonical_json(entry without entry_hash))`; the first `prev_hash` is 64 zeros. `ledger_verify()` recomputes the chain. `ledger_append` assigns `seq`, `ledger_id` (`"led_" + entry_hash[:12]`), `prev_hash` and `entry_hash`.

---

## 6. Universe and seed graph

### 6.1 The 42 entities

All 42 yfinance symbols, both alternate symbols and all five factor symbols were checked on 4 December 2026 and return daily history from 2019 (Credo from its January 2022 listing). ADRs and US listings are used where they exist; local tickers otherwise.

| entity_id | Short name | Ticker | yfinance | Alt | Country | Calendar | Role class | Hub |
|---|---|---|---|---|---|---|---|---|
| nvda | Nvidia | NVDA | NVDA | | US | US | chip_designer | yes |
| amd | AMD | AMD | AMD | | US | US | chip_designer | |
| avgo | Broadcom | AVGO | AVGO | | US | US | chip_designer | |
| mrvl | Marvell | MRVL | MRVL | | US | US | chip_designer | |
| intc | Intel | INTC | INTC | | US | US | chip_designer | |
| qcom | Qualcomm | QCOM | QCOM | | US | US | chip_designer | |
| msft | Microsoft | MSFT | MSFT | | US | US | cloud_buyer | yes |
| googl | Alphabet | GOOGL | GOOGL | | US | US | cloud_buyer | yes |
| amzn | Amazon | AMZN | AMZN | | US | US | cloud_buyer | yes |
| meta | Meta | META | META | | US | US | cloud_buyer | yes |
| orcl | Oracle | ORCL | ORCL | | US | US | cloud_buyer | |
| aapl | Apple | AAPL | AAPL | | US | US | device_maker | yes |
| tsmc | TSMC | TSM | TSM | 2330.TW | TW | US | foundry | yes |
| samsung | Samsung Electronics | 005930 | 005930.KS | | KR | KR | memory | |
| skhynix | SK Hynix | 000660 | 000660.KS | | KR | KR | memory | |
| mu | Micron | MU | MU | | US | US | memory | |
| asml | ASML | ASML | ASML | | NL | US | equipment | |
| amat | Applied Materials | AMAT | AMAT | | US | US | equipment | |
| lrcx | Lam Research | LRCX | LRCX | | US | US | equipment | |
| klac | KLA | KLAC | KLAC | | US | US | equipment | |
| tel | Tokyo Electron | 8035 | 8035.T | | JP | JP | equipment | |
| advantest | Advantest | 6857 | 6857.T | | JP | JP | equipment | |
| ase | ASE Technology | ASX | ASX | 3711.TW | TW | US | packaging | |
| amkr | Amkor | AMKR | AMKR | | US | US | packaging | |
| smci | Super Micro | SMCI | SMCI | | US | US | server_maker | |
| dell | Dell | DELL | DELL | | US | US | server_maker | |
| hpe | Hewlett Packard Enterprise | HPE | HPE | | US | US | server_maker | |
| honhai | Hon Hai (Foxconn) | 2317 | 2317.TW | | TW | TW | server_maker | |
| quanta | Quanta Computer | 2382 | 2382.TW | | TW | TW | server_maker | |
| wistron | Wistron | 3231 | 3231.TW | | TW | TW | server_maker | |
| wiwynn | Wiwynn | 6669 | 6669.TW | | TW | TW | server_maker | |
| anet | Arista | ANET | ANET | | US | US | networking | |
| cls | Celestica | CLS | CLS | | CA | US | networking | |
| cohr | Coherent | COHR | COHR | | US | US | networking | |
| lite | Lumentum | LITE | LITE | | US | US | networking | |
| crdo | Credo | CRDO | CRDO | | US | US | networking | |
| vrt | Vertiv | VRT | VRT | | US | US | power_cooling | |
| delta | Delta Electronics | 2308 | 2308.TW | | TW | TW | power_cooling | |
| mpwr | Monolithic Power | MPWR | MPWR | | US | US | components | |
| ibiden | Ibiden | 4062 | 4062.T | | JP | JP | components | |
| swks | Skyworks | SWKS | SWKS | | US | US | components | |
| crus | Cirrus Logic | CRUS | CRUS | | US | US | components | |

**Hubs (7):** `nvda`, `tsmc`, `msft`, `googl`, `amzn`, `meta`, `aapl`. A hub is a company whose shocks the product answers questions about and whose large moves feed the kill test.

**Factor symbols:** `SPY` (US market), `^TWII` (Taiwan), `^KS11` (Korea), `^N225` (Japan), `SOXX` (theme: semiconductors). A node's market factor follows its `calendar`.

Builder A fills `name`, `role` (plain-language, as in the mock: "Makes Nvidia's chips"), `currency`, `cik` (from `https://www.sec.gov/files/company_tickers.json`), `founder_led` and `aliases` in `data/seed/entities.csv`. The alternate symbol is fetched and stored but not used by the Phase 1 engine.

### 6.2 Seed edge methodology

**Target:** about 150 current edges (accept 130–170): roughly 90 `supplier`, 35 `customer`, 25 `rival`. Quality beats count; do not pad.

**Hard rules.**

1. **Every edge has at least one evidence item: a source document URL and a verbatim quote** stored as a `claim` against a snapshotted `document`. The seed loader refuses an edge without one.
2. **No invented numbers.** `exposure_mean` comes from exactly one of three bases, recorded in `exposure_basis`:
   - `disclosed`: the number appears in the quote ("accounted for 19% of total revenue"). The loader checks that the figure parsed from the quote equals `exposure_mean`.
   - `derived`: computed from disclosed numbers (for example a named customer's dollar purchases divided by total revenue). `derivation` states the arithmetic, and each input has its own claim.
   - `class_prior`: the relationship is documented but its size is not. `exposure_mean` and `exposure_n_eff` are taken from the fixed table below, `inferred = 1`, and `tier = inference` for the exposure even though the existence claim cites a filing.
3. **Inferred edges are allowed and flagged.** Naming an anonymised customer ("Customer A, 13% of revenue") is inference: the percentage is `disclosed`, but `p_exists` is at most 0.7, `inferred = 1`, and `derivation` states the reasoning and cites a second document that supports the name.
4. Quotes are verbatim, 20 to 400 characters, and must be found in the stored snapshot after normalisation (Unicode NFKC, collapsed whitespace, straightened quotes, case-insensitive). `ripple-data verify-seed` enforces this and runs in tests against the committed seed.

**Class-prior table (hand-set, documented priors, not facts):**

| Situation | exposure_mean | exposure_n_eff | p_exists |
|---|---|---|---|
| Supplier named by the hub in a filing, share undisclosed | 0.05 | 2 | 0.95 |
| Supplier relationship reported by company IR or annual report, share undisclosed | 0.05 | 2 | 0.9 |
| Customer dependence (dst buys from src), share undisclosed | 0.10 | 2 | 0.9 |
| Rival, both companies name each other as competitors in filings | 0.50 | 4 | 1.0 |
| Rival, named by one side only | 0.25 | 4 | 0.9 |
| Anonymised customer whose name is inferred | disclosed value | 20 | 0.5 to 0.7 |

**Mapping evidence to edge fields.**

- `exposure_n_eff` for `disclosed` and `derived` edges: `2 + 60 × confidence`, with `confidence` from the deterministic score of section 9.6 (a fresh 10-K disclosure gives about 0.95, so about 59).
- `sign_prior`: `supplier` 0.95, `customer` 0.85, `rival` 0.40 (probability that dst moves in the same direction as src).
- `lag_class`: `immediate` for US-calendar destinations at hop 1 with a `disclosed` or `derived` exposure; `next_session` for TW, KR and JP calendars; `drift` for `class_prior` edges.
- `period`: the fiscal period of the evidence (`FY2025`). `valid_from`: first day of that fiscal year. `valid_to`: null for the latest period.
- Where a filing gives several years, load the latest as current and earlier years as closed versions (`valid_to` set). This is optional and helps the kill test.

**Sources, in order of preference.**

1. **EDGAR 10-K (US filers) and 20-F (TSMC, ASML, ASE):** customer-concentration notes ("customers accounting for 10% or more"), segment and geographic disclosures, risk factors naming suppliers and manufacturers, and competition sections naming rivals. Use the submissions API (`https://data.sec.gov/submissions/CIK##########.json`) to locate the latest annual filing and the XBRL company-concept API for `ConcentrationRiskPercentage` facts; fetch primary documents from `https://www.sec.gov/Archives/edgar/data/...`. Confirm endpoint shapes against the live service during the build.
2. **Counterpart filings:** a US filer naming an Asian supplier or customer (Nvidia naming its foundries, memory suppliers and server manufacturers; Apple's supplier disclosures).
3. **English annual reports and investor-relations pages** of Samsung, SK Hynix, Tokyo Electron, Advantest, Hon Hai, Quanta, Wistron, Wiwynn, Delta and Ibiden, tier `company_ir`, hand-entered.

News articles are not used in the seed. Document snapshots committed to the public repository are limited to SEC filings and company-published reports, trimmed to the sections that contain quotes plus 2,000 characters of context either side; `sha256` is computed over the stored text.

**Seed file format** (`data/seed/`): `entities.csv`; `edges.jsonl` (one object per edge with `edge` fields and a `claims` array of `{doc_url, quote, value, unit, period, subject_id, object_id, slot_kind}`); `documents.jsonl` (metadata); `docs/<sha256>.txt` (text); `events.jsonl` (section 6.3); `priors.json` (the table above). `ripple-data build --offline` rebuilds everything except prices from these files without network.

**Fair access.** One `EdgarClient` with a token bucket at `RIPPLE_SEC_MAX_RPS` (8), the configured generic User-Agent, a persistent fetch cache keyed by URL, exponential backoff on 429 and 503, and a hard stop after three consecutive 403 responses. No bot checks are bypassed anywhere; a source that challenges automated clients is dropped.

### 6.3 Seed events

The event study needs dated historical events per shock class, each with a source URL and verbatim quote, in `data/seed/events.jsonl`. Entities may be outside the universe (their prices are fetched by symbol).

- `key_person_departure`: at least 15 CEO or founder departures at large technology and semiconductor companies since 2010, located through 8-K Item 5.02 filings. `event_date` is the first US session that could react. Features: `onset` (`sudden`, `planned`), `successor` (`insider`, `outsider`, `unnamed`), `founder` (`yes`, `no`).
- `customer_spend_cut`: at least 12 announced capital-spending or order cuts by large chip buyers since 2015 (for example foundry and memory-maker capex reductions, hyperscaler capex guidance cuts), from 8-K earnings exhibits or 6-K filings. Features: `onset` (`sudden`, `planned`), `size` (`small` below 15%, `large` otherwise). `magnitude` is the announced cut as a fraction where the filing states it, otherwise null.

Dates and details are verified against the filing; nothing is entered from memory. Reactions are computed by code (section 7.3), never typed.

---

## 7. Market data, returns and the kill test

### 7.1 Scenario clock and time grid

Every scenario runs on one fixed clock: the shock is announced on a **Monday at 16:30 New York time**, just after the US close; `t_hours` counts calendar hours from then to 720 (30 days). New York winter time is assumed throughout. Market hours on this clock: Tokyo and Seoul open at 2.5 and close at 9.0; Taipei opens at 3.5 and closes at 8.0; the US opens at 17.0 and closes at 23.5; all repeat every 24 hours on weekdays.

`scenario_grid()` returns 32 points:

- Intraday (first day, `kind = intraday`, `us_sessions = 0`): 0, 0.25, 1, 2.5, 3.5, 6, 9, 17, 18, 20.
- US closes (`kind = close`, `us_sessions = 1..21`): 23.5, 47.5, 71.5, 95.5, 167.5, 191.5, 215.5, 239.5, 263.5, 335.5, 359.5, 383.5, 407.5, 431.5, 503.5, 527.5, 551.5, 575.5, 599.5, 671.5, 695.5.
- End: 720 (`us_sessions = 21`).

### 7.2 Prices and market state (builder A)

- Daily bars for 42 primary symbols, 2 alternates and 5 factors from `RIPPLE_PRICE_START` to today through `YFinanceSource` (`auto_adjust` on; one batched request; cached in `price_bar`). The bars are **not committed** to the public repository.
- Log returns from `adj_close`. A return is missing when either day is missing; no forward fill.
- **Market model**, per node, over the last 250 sessions ending 21 sessions before the date of interest: `r_i = a + β_m × r_market(calendar) + ε`. The **abnormal return** is `AR_i = r_i − β_m × r_market`. For non-US calendars the market factor is the local index on the same local date.
- **Theme factor:** `θ = AR of SOXX` against SPY. **Theme beta:** slope of `AR_i` on `θ` over the same window. For non-US calendars, `θ` of US date d is paired with the local date d+1.
- `idio_vol_daily`: EWMA (λ = 0.94) standard deviation of `AR_i − β_theme × θ`.
- `vol_ewma_annual`: EWMA (λ = 0.94) standard deviation of raw daily returns × √252.
- `implied_vol_annual = vol_ewma_annual`, `iv_source = proxy_ewma_realised`. This is the options stand-in; the field and adapter stay the same when a real surface arrives.
- `mcap_usd`: from yfinance where available, converted with the latest `KRW=X`, `TWD=X`, `JPY=X` closes from the same source; null if unavailable. Marked prototype data.
- `market_state` is recomputed by `ripple-data build` for the latest date.

### 7.3 Event reactions (builder A; also used by `add_event`)

For an event on `event_date` with symbol S: `sigma_daily` is the EWMA standard deviation of `AR_S` through the session before the event. Windows: `reaction_1` is the abnormal return of the event session; `drift_2_21` is the cumulative abnormal return of sessions 2 to 21. Standardised values: `z = CAR / (sigma_daily × sqrt(h))` with h = 1 and 20. The same two windows are computed for the theme factor (`series = theme`, using the theme's own EWMA sigma). `car_pct` is in percent points.

### 7.4 The kill test (builder A, `make killtest`)

**Status.** Version 1 of this test (the earlier text of this section) ran on 40 hub-move days from 2022-01-03 to 2026-10-29 and returned `MARGINAL`: mean Spearman 0.049 for M against 0.029 for B1 (gain 0.020, bootstrap probability 0.86, 95% interval −0.016 to 0.057), NDCG@10 0.387 against 0.391. A label-permutation placebo reached that gain in 12.5% of draws, so the gain is not distinguishable from zero. **That result stands and is treated as not passed** (DECISIONS P24): the pause before any external demo applies. Builder A copies the version 1 files unchanged to `data/reports/kill_test_v1.json` and `kill_test_v1.md`. Nothing computed on those 40 days can change that verdict; from now on they are the **development set** and every number from them is labelled exploratory. This section is version 2. It was written before any holdout day was scored and is the pre-registration for the next run (DECISIONS P25–P31).

**Holdout result (5 December 2026).** Scored once on 76 days: B2 against B1 `MARGINAL` (gain 0.014, P 0.62, NDCG 0.403 against 0.434, `p_placebo` 0.002); M against B1 `FAIL` (gain 0.006, `p_placebo` 0.068). Not passed (DECISIONS P39). The holdout days are exploratory from now on. The rules below are unchanged for the record; the forward set also follows the "Forward registration" paragraph near the end of this section, written before any forward day existed.

**Question.** On days when a hub moves sharply, do direct, evidenced links to the hub rank and sign the moves of the other companies better than sector beta alone, and better than the same links attached to the wrong companies? No LLM is involved.

**Hub-move days.** Selection is unchanged from version 1, including the abnormal-return definition of section 7.2 for the hub's score, so the candidate list is identical:

1. For each of the 7 hubs and each US session d from 2022-01-03 to the latest date: `score = |AR_hub,d| / σ_hub,d−1`, with σ the EWMA (λ = 0.94) standard deviation of the hub's abnormal return through d−1 (at least 120 observations).
2. Candidate if `score ≥ 3.0`.
3. Drop macro days: `|r_SPY,d| ≥ 2 × EWMA σ_SPY,d−1`.
4. If several hubs qualify on one date, keep the hub with the highest score.
5. A day needs at least 25 scored names (after the exclusions below); thinner days are skipped and counted.

**Three day sets.**

| Set | Days | Use |
|---|---|---|
| Development | The 40 days of version 1 (the 40 highest scores) | Fitting and exploration only. Never a verdict |
| Holdout | Every other candidate up to 2026-12-04 (116 candidates less the 40; scores from 3.0 to about 4.7) | Scored **once**, with everything frozen. Gives the verdict |
| Forward | Every candidate on a US session after 2026-12-04, as it occurs, no cap | Scored with the parameters and the graph version current on that day; cumulative verdict reported at 20 and at 40 days |

The holdout is valid only if nobody has scored a model on those days. Builder A states in the report whether any earlier run, script or notebook touched them; if one did, the holdout verdict is reported as `COMPROMISED` and only the forward set counts. The coordinator commits this section before the holdout is scored; that commit is the registration.

**Realised target** for neighbour i on hub day d.

- US-calendar names: `AR_i,d` as in section 7.2.
- TW, KR and JP names: the local index is not used, because TSMC, Samsung and SK Hynix dominate their own indexes and adjusting against them removes part of the hub's effect. For local session t let `u(t)` be the latest US session dated strictly before t. `AR^kt_i,t = r_i,t − β^us_i × r_SPY,u(t)`, with `β^us_i` the slope (with intercept) of `r_i,t` on `r_SPY,u(t)` over the 250 local sessions ending 21 sessions before d. The target is `AR^kt_i,t + AR^kt_i,t+1` for the local session t dated d and the next one. The theme beta of these names inside the kill test is the slope of `AR^kt_i,t` on `θ_u(t)` over the same window, and their theme term uses `θ_u(t) + θ_u(t+1)`. `market_state` (section 7.2) is not changed.
- Names with missing data that day are skipped, as before.

**Scored set.** All entities except the day's hub, less any other hub for which d is one of its own earnings sessions (the filing date in `data/seed/earnings_days.csv` or the next US session, the rule the code already uses for the hub). Reason: that company's move is its own news. Other hubs stay in on all other days. Non-hub earnings dates are not in the seed, so non-hub names are never excluded; this is a stated limitation.

**Predictions** (percent points, all using only data before d for betas and volatilities):

- `B1` sector beta: `ŷ_i = β_theme,i × φ_hub × AR_hub,d`.
- `B2` direct revenue share: `ŷ_i = e_i,hub × AR_hub,d`, where `e` is the direct `supplier` exposure from the hub and 0 where there is no such edge. B2 has no fitted parameter.
- `M` Ripple propagation: `ŷ_i = B1_i + g_i`, where `g` is the three-hop graph channel of section 8.4 with exposure exponent α = 0.5, hop decay δ = 0.5, mean exposures, `p_exists` as a multiplier and `(2 × sign_prior − 1)` as the sign.
- `B1*` realised sector (reported only, not a forecast): `ŷ_i = β_theme,i × θ_d`. It shows how much the sector move explains once it is known.

**Fitting.** `φ_hub` and `κ_*` are fitted on the development set only, by the version 1 method with the version 2 target: `φ_hub` is the slope through the origin of θ on `AR_hub` across the hub's own days, shrunk toward the pooled slope with prior weight equal to 5 days; `κ_supplier`, `κ_customer`, `κ_rival` are pooled least squares through the origin of `u_i,d = y_i,d − β_theme,i × θ_d` on `x_type,i,d = (2 × sign_prior − 1) × p_exists × e^α × AR_hub,d`, negative estimates clipped to 0. Standard errors are clustered by day. Inside the development set the fit is leave one day out. For the holdout and the forward set the all-development-days fit is frozen; no holdout or forward day ever enters a fit used to score it.

**Metrics per day, then averaged over days.**

- **Spearman ρ** between `ŷ` and the realised target across the scored set (signed, average ranks, 0 when either side is constant).
- **NDCG@10, tie-averaged:** order names by `|ŷ|` descending. Position k has discount `1 / log2(k + 1)` for k ≤ 10 and 0 beyond. Names with equal `|ŷ|` (to 1e-12) that occupy positions a to b each receive the mean discount of positions a to b. `DCG = Σ gain_i × discount_i` with gain the realised `|target|` in percent points; normalised by the DCG of the ideal ordering. This is the expected NDCG over random tie orders and replaces the alphabetical tie-break, which was a bug.
- Direction hit rate among names with `|ŷ|` in the top 10 (reported, not part of the verdict; rivals reported separately).

**Placebo.** Draw a uniform random permutation of the non-hub entity IDs and apply it to every non-hub endpoint of every edge; hubs keep their place, and prices, betas and targets stay with the true names. Recompute the model on the permuted graph (for M on the development set this includes the leave-one-day-out refit; on the holdout the frozen parameters are used) and its mean Spearman gain over B1. 1,000 permutations, seed 20261204. `p_placebo = (1 + number of permutations with gain ≥ the real gain) / 1001`.

**Verdict** of a model X against B1 on a day set:

- `PASS` if all four hold: mean ρ(X) − mean ρ(B1) ≥ 0.05; a paired bootstrap over days (10,000 resamples, seed 20261204) gives P(mean ρ(X) > mean ρ(B1)) ≥ 0.90; mean NDCG@10(X) ≥ mean NDCG@10(B1); `p_placebo ≤ 0.05`.
- `MARGINAL` if the gain is positive and `p_placebo ≤ 0.05` but another condition fails. The links carry signal; the size is unproven.
- `FAIL` otherwise. A gain that the placebo reaches more than 1 time in 20 is a fail, whatever its sign.
- `INCONCLUSIVE` with fewer than 15 days.

**Primary and secondary.** The primary, verdict-giving comparison is **B2 against B1 on the holdout**. It was B2, not M, that showed signal on the development set (0.080 against 0.029, placebo percentile 99), and that observation was not pre-registered, so it is a hypothesis until the holdout confirms it. M against B1 gets the same verdict function and is reported as secondary. Reported without a verdict: M with first hop only; suppliers only; customers only; rivals only; theme off; other hubs removed from the scored set on every day; Asian names excluded; α = 1.0; excluding the hub's earnings days. None of these can be promoted to a verdict after the fact.

**Null check (test).** In the synthetic world with no graph effect, the verdict function returns `FAIL` on at least 18 of 20 seeds.

**Report.** `data/reports/kill_test.json` and `kill_test.md`, with three blocks: development (exploratory), holdout (verdict), forward (running). Each block: per-day rows with hub, date, score, n names, ρ and NDCG for B1, B2, M, B1*; means; bootstrap interval; placebo mean, 95th percentile and `p_placebo`; verdicts for B2 and M; the reported variants. Fitted parameters with day-clustered standard errors. The markdown opens with one plain-language paragraph giving the holdout verdict. Limitations stated: the latest edge versions are applied to past dates; yfinance is an unofficial source; holdout shocks are smaller than development shocks, so a real effect may look weaker there; non-hub earnings are not excluded; SOXX holds the hubs, so `φ` for nvda and tsmc is partly mechanical (it cannot change B1's ranking within a day, which depends only on `β_theme` and the sign of `φ`, but it overstates the theme channel's size); the holdout's integrity statement.

**Parameters for the engine.** The same code writes the development-set `κ_*` and `φ_hub` to `model_param` with `source = fitted`, day-clustered standard errors as `normal` sigma and `n_obs`. Holdout days are not added to this fit before the holdout is scored.

**Forward registration (version 2.1, 5 December 2026; DECISIONS P40).** Applies to the forward set only. Everything above holds, with these additions.

- **Matched placebo.** `p_placebo` compares real links with random ones, and random links score below B1 by about B1's own Spearman, so it does not test "better than the sector". Added: cut the non-hub entities into three equal-count bands by `β_theme` (kill-test definition for TW, KR and JP names) as of the last session on or before 2026-12-04; freeze the cut points and the list and print them in the report; an entity added later joins the band its first `β_theme` falls in. Permute labels within bands only, 1,000 draws, seed 20261205, giving `p_matched` by the same formula. On the forward set `PASS` and `MARGINAL` need `p_matched ≤ 0.05` in addition to every existing condition; otherwise `FAIL`. The report also prints the placebo's mean Spearman for the model itself, not only its gain.
- **Parameters.** `φ_hub` and `κ_*` are refitted once on all 116 past days (development plus holdout) by the method above and frozen through forward day 40. A forward day is scored with the parameters and the graph in force on that day, and is never re-scored.
- **Range test.** For each forward day d and each scored name i with a direct `supplier` edge from the hub: `c_i = B1_i + κ_supplier × x_supplier,i,d`; range `[c_i + σ_i,d−1 × q10, c_i + σ_i,d−1 × q90]`, with σ the EWMA (λ = 0.94) standard deviation of the name's abnormal return and `q10`, `q90` the empirical percentiles of `(y − c) / σ` over the same kind of name-days in the 116 past days. Baseline: the same with `c_i = B1_i` and its own percentiles. Interval score of a range `[l, u]` for outcome y at 80%: `(u − l) + 10 × max(l − y, 0) + 10 × max(y − u, 0)`. The test passes when there are at least 100 name-days, coverage is between 0.70 and 0.90, and the mean interval score is below the baseline's in at least 90% of 10,000 paired bootstrap resamples over days (seed 20261205); with fewer than 100 name-days it is `INCONCLUSIVE`.
- **Checkpoints.** Cumulative verdicts and the range test at 20 and at 40 forward days; day 40 is final. Numbers shown before a checkpoint are labelled running, not a verdict.
- **What a checkpoint triggers.** Price ranges for direct suppliers may be shown only after a checkpoint where B2 against B1 is `PASS` and the range test passes. A return at day 20 is withdrawn if day 40 is not `PASS`. Not `PASS` at day 40 ends ranges in this form.

**What the verdict triggers.** The app shows the version 1 result, the holdout verdict and the running forward block in the Track record view, in plain words. The coordinator makes no external demo until the user has answered item 6 of "Needs the user" in `docs/DECISIONS.md`, which sets what each verdict means for the product.

---

## 8. Simulation engine (builder B)

Pure functions of a `ScenarioSpec`. No I/O in `simulate`. NumPy, vectorised over runs; arrays are `(runs, nodes, grid)`.

### 8.1 Building the spec: `build_spec(shock, kb, run_id)`

1. `kb.neighbourhood(shock.target_id, hops=2)`; nodes are the hub plus every entity reached; `hop` from the subgraph; `via_id` is the predecessor on the path with the largest product of `p_exists × exposure_mean^0.5`.
2. One `SpecNode` per entity with its `MarketState`. `lag_class` and `onset_hours`:

   | Node | lag_class | onset_hours |
   |---|---|---|
   | Hub | immediate | 0 |
   | Hop 1, US calendar, edge on its `via` path not `class_prior` | immediate | 0.05 |
   | Hop 1, JP or KR calendar | next_session | 2.5 |
   | Hop 1, TW calendar | next_session | 3.5 |
   | Hop 2, or any node whose `via` edge is `class_prior`, US calendar | drift | 17.0 |
   | Same, Asian calendars | drift | 26.5 (JP, KR), 27.5 (TW) |

3. Edges: `kb.edges_between(node ids)`.
4. Slots, all with `status = kb`:
   - per edge: `edge:{id}:exposure` = `beta {mean, n_eff}`; `edge:{id}:exists` = `bernoulli {p}`; for rivals `edge:{id}:sign` = `bernoulli {p = sign_prior}`. Confidence and evidence IDs come from the edge. `age_days` from the edge's `recorded_at`.
   - `shock:priced_in` = `beta {mean = shock.priced_in_prior, n_eff = 10}`, confidence 0.3.
   - `shock:magnitude` (spend cut only) = `point {value = shock.magnitude}`, confidence 1.0.
   - `shock:analogues` = `AnalogueSet` of all `kb.events(shock.shock_class)` IDs, confidence `min(1, n_events / 30)`.
   - `player:peer_buyers:policy` = the base-rate `PolicyTable` (section 8.6), `source = base_rate`, confidence 0.3.
5. `params`: the engine's prior table (section 8.8) overlaid with `kb.model_params()`: a fitted parameter replaces the prior after normal shrinkage `post = (fit/se² + prior/s²) / (1/se² + 1/s²)` with the posterior sigma alongside.
6. `events`: `kb.events(shock_class)`. `players`: the one player for this shock (section 8.6). `grid`: `scenario_grid()`. `input_hash` per section 4.6.

### 8.2 Base reaction of the hub

Let `E` be the events named by `shock:analogues`. For event e, the kernel weight is `w_e = exp(−γ × d_e)`, where `d_e` is the number of feature keys present in both `shock.features` and `e.features` whose values differ, and γ is `kernel_gamma`. `n_eff = (Σw)² / Σw²`.

For each of the two windows (reaction `h = 1`, drift `h = 20`) and for both series (firm, theme):

- `μ_a`, `s_a`: weighted mean and standard deviation of `z`; `μ_class`: unweighted mean over the class.
- `μ_post = (n_eff × μ_a + κ0 × μ_class) / (n_eff + κ0)` with `κ0 = shrink_kappa0`.
- `s_post = max(s_a, 0.5) × sqrt(1 + 1 / n_eff)`; `df = max(n_eff − 1, 2.5)`.
- Per run: `Z = μ_post + s_post × T_df`.

Then, with `σ_hub = implied_vol_annual / sqrt(252)` in percent points, `π` drawn from `shock:priced_in`, and `m_scale = clip(magnitude / m_ref, 0.25, 3)` for spend cuts and 1 otherwise:

- `R1 = Z_firm,1 × σ_hub × (1 − π) × m_scale` (hub reaction by the first US close).
- `D = Z_firm,20 × σ_hub × sqrt(20) × (1 − π) × m_scale` (hub drift over sessions 2 to 21).

With fewer than 3 events the class falls back to `μ_post = 0`, `s_post = 1.5`, `df = 2.5`, and the snapshot carries the flag `few_analogues`.

### 8.3 Theme (factor) channel

- `key_person_departure`: `f1 = φ_hub × R1`, `fD = φ_hub × D`, with `φ_hub` drawn per run from its parameter (`phi_theme:{hub_id}`, falling back to `phi_theme_pooled`).
- `customer_spend_cut`: `f1 = Z_theme,1 × σ_theme × (1 − π) × m_scale`, `fD = Z_theme,20 × σ_theme × sqrt(20) × (1 − π) × m_scale`, with `σ_theme = kb.theme_vol_daily()` carried in the spec as parameter `theme_vol_daily`.

Node i (not the hub) receives `β_theme,i × f`.

### 8.4 Graph channel

Per run draw: `exists_e ~ Bernoulli`, `e_e ~ Beta`, `sign_e = +1` for supplier and customer edges and `±1` from the sign slot for rivals, `κ_type` (truncated at 0), `δ` (clipped to [0.1, 0.9]), `κ_rev`.

- Pass-through matrix, destination row, source column: `W[dst, src] = sign × κ_type × e^α × exists`.
- `W̃` is `W` with the hub's row and column set to zero (nothing flows back into the hub or out of it a second time).
- **Return impulse** (hub's own move passed to neighbours): `x = c_class × R1` at the hub, where `c_class = class_return_multiplier:{shock_class}` (0 for spend cuts: a buyer's own share-price reaction is not what hits its suppliers).
- **Demand impulse** (spend cuts only): for each `supplier` edge from the hub to j, `d_j = κ_rev × e_j × exists_j × (−magnitude) × 100`.
- First hop: `g1 = W[:, hub] × x + d`.
- Three hops in total: `g = g1 + δ × W̃ g1 + δ² × W̃² g1`.
- The drift part `gD` repeats this with `D` in place of `R1` and no demand impulse.

The fundamental cross-check of the architecture is reported, not used: for spend cuts each first-hop supplier's driver list includes the implied revenue change `e × magnitude` as a `TextTemplate` reference.

### 8.5 Timing and paths

- Arrival curve for node i: `F_i(t) = 1 − exp(−((t − onset_i) / τ_c)^k_c)` for `t > onset_i`, else 0, with `(τ, k)` by lag class and `τ` drawn per run (lognormal, sigma 0.3).
- Drift ramp: `ramp(t) = clip((t − 23.5) / 696.5, 0, 1)^0.5`.
- Player ramp: `P(t) = 1 − exp(−(t − t_dec) / τ_drift)` for `t > t_dec`, else 0.
- **Effect path** of node i: `effect_i(t) = (β_i × f1 + g_i) × F_i(t) + (β_i × fD + gD_i) × ramp(t) + sec_i × P(t)`. For the hub: `R1 × F_hub(t) + D × ramp(t) + sec_hub × P(t)`.
- **Total path:** `total_i(t) = effect_i(t) + recal × idio_vol_daily_i × 100 × B_i(u(t))`, where `B` is a standard Brownian path evaluated at elapsed US sessions `u(t)` (`t / 23.5` during the first day, then `us_sessions`).
- **Baseline** per node: `half_width_80[i] = 1.2816 × implied_vol_annual × 100 × sqrt(u(t_i) / 252)`.
- Quantiles across runs with `numpy.quantile` (linear). `sigma_units_final = effect p50 at the end / (implied_vol_annual × 100 × sqrt(21 / 252))`. `prob_down` is the share of runs with a negative final effect.
- `timing_confidence = "prior"` for every node in Phase 1.

### 8.6 The player: `peer_buyers`

One player type with a three-action menu. Its members and labels depend on the shock class; the action IDs do not.

| | `key_person_departure` at hub H | `customer_spend_cut` at hub H |
|---|---|---|
| Members | `cloud_buyer` and `device_maker` entities with a `supplier` edge making H their supplier | The other `cloud_buyer` entities |
| Name | "Cloud buyers" (or "Big customers" if none is a cloud buyer) | "Other cloud buyers" |
| `hold` | Keep orders steady: no secondary shock | Keep spending plans: no secondary shock |
| `trim` | Slow some orders: each member cuts purchases from H by `action_trim_cut` | Follow with cuts: each member cuts spend with its suppliers by `action_trim_cut` |
| `counter` | Move orders to rivals: as `trim`, plus H's rivals gain | Step in: each member raises spend with its suppliers by `action_counter_raise` |

- **State bucket** per run from the standardised severity `s = |Z_firm,1|` (key person) or `|Z_theme,1|` (spend cut): `mild` below 1, `moderate` from 1 to 2, `severe` above 2.
- **Policy:** the slot's `PolicyTable` gives probabilities per bucket. The base-rate table is a documented prior: mild (0.85, 0.10, 0.05), moderate (0.70, 0.20, 0.10), severe (0.50, 0.30, 0.20). When research fills the slot, it has already been blended: `p = λ × p_LLM + (1 − λ) × p_base`, `λ = lambda_policy = 0.5`, renormalised.
- **Secondary shock** (the action library; magnitudes are pre-registered priors, never LLM-chosen): a demand impulse of `∓cut` from each member through the same demand formula as section 8.4, `sec1_j = Σ_members κ_rev × e_j,member × exists × (∓cut) × 100` over `supplier` edges from the member (under a key-person shock only the edges whose destination is H, since the members cut purchases from H alone), then two further hops through `W` with the members' rows and columns zeroed. For `counter` under a key-person shock, each rival r of H also receives `+κ_rev × overlap_r × exists × cut × share_H × 100`, where `share_H` is the summed exposure of H to the members.
- **Outputs:** `histogram` (share of runs per action), `moves` (a "checking exposure" move at the US open and the decision at `decision_t_hours = 48`, with the chosen-share value ID), and `scenarios`: runs grouped by sampled action, each with its probability and per-node final medians.

Zero LLM calls happen inside the simulation.

### 8.7 Coverage, value of information, drivers, confidence, diff, provenance

- **`coverage(spec)`** returns the spec's slots with `voi` set. Every pass uses the same 500 runs (common random numbers); parameters stay sampled in every pass. VOI is defined per slot family (DECISIONS P13), because the two families answer different questions:
  - **Shock family** (slot IDs starting `shock:`): how large is the shock. Two passes: all slots sampled, and slot s fixed at its mean. `voi_s = max(0, 1 − Var(score | s fixed) / Var(score))`, where `score` is the sum over the ten largest nodes (by `|effect p50|` at the end, hub included) of their final effect.
  - **Exposure family** (every other slot: `edge:*` and `player:*`): given the shock, who is exposed and by how much. Let `T` be the ten largest non-hub nodes by `|effect p50|` at the end of the all-sampled pass (ties by entity ID; all non-hub nodes if there are fewer than ten). The *reference pass* fixes every shock-family slot: `shock:priced_in` and `shock:magnitude` at their means, and each analogue window's `z` at its mean, or at minus its scale when that window uses the fallback of section 8.2 (whose mean is 0 and would zero every effect). For slot s, one more pass fixes s at its mean on top of the reference. `voi_s = max over i in T of max(0, 1 − Var(final_i | reference, s fixed) / Var(final_i | reference))`; a node whose reference variance is 0 contributes 0. In words: the largest share of any top-ten name's remaining range, once the size of the shock is set aside, that resolving this slot would remove.
  - A `point` slot, a slot that fixing does not change, and any slot when the relevant variance is 0 have VOI 0. Values are clipped to [0, 1].
  - Slots with `voi ≥ 0.02` and `confidence < 0.8` get `status = open`, in both families; the rest keep their status. The gap round's `voi ≥ 0.05` (section 9.1) also applies to both. Parameters and market state are not slots and have no VOI.
  - Cost: two shared passes plus one per slot, all at 500 runs, inside the 3 s budget of section 8.9.
- **Drivers** per node: a deterministic pass with every slot and parameter at its mean decomposes the final effect into the theme term, one term per first-hop edge on a path to the node, and the secondary-shock term; `share` is each term's absolute size over the sum, top four kept. Edge terms carry the edge's exposure slot ID and evidence IDs. Drivers describe what a node's move is made of; they are not used to explain a change between snapshots (that is `diff`, below), so they do not need to carry the `exists`, `sign`, `shock:priced_in` or `shock:magnitude` slots.
- **Node confidence:** share-weighted mean of driver slot confidences (the theme term counts as 0.6; the analogue slot uses its own). `confidence_level`: 3 at 0.75 or more, 2 at 0.45 or more, else 1.
- **Ranks:** by `|effect p50|` at the end, hub first as rank 0. `rank_prev` from the `previous` snapshot.
- **`diff(previous_spec, previous, current_spec, current)`** says what the change of inputs did to the numbers, and which input did it. It is stateless (section 4.4) and never reports Monte Carlo noise, because the two published snapshots are never compared with each other to decide whether something changed: they come from different seeds (section 8.9) and often from different run counts (DECISIONS P15).
  1. **Same inputs, nothing to say.** If `previous_spec.input_hash == current_spec.input_hash`, return `[]`. No simulation runs.
  2. **Matched baseline.** Otherwise re-simulate `previous_spec` with the current snapshot's `seed` and `n_runs` (common random numbers: every draw whose slot or parameter did not change is identical in both passes). Only final effects are needed: per node the median, `p10`, `p90` and the rank by `|median|` (hub rank 0, ties by entity ID). No total paths, drivers or texts. Below, `b` is this matched baseline, `a` the current snapshot, and `W = p90 − p10` of the final effect.
  3. **Detection, on the matched pair `b → a`:**
     - `median`: `|a.p50 − b.p50| > max(0.3, 0.03 × W_a)` (DECISIONS P14).
     - `range`: `W_b > 0` and `|W_a − W_b| / W_b > 0.2`.
     - `rank`: the node's rank differs, and it traded places with at least one node j whose gap to it, `|p50_i| − |p50_j|`, moved by more than 0.1 points between `b` and `a`. A swap of two near-tied names is not news.
  4. **Consistency with the screen.** An item is emitted only if the published values moved the same way: the sign of `current − previous` for that field (median, width, or rank) equals the sign of `a − b`. `DiffItem.before` and `.after` are the published values (`previous` and `current`), so an item never contradicts what the user saw.
  5. **Cause, by reverting** (DECISIONS P16). Candidates are the slots present in both specs whose `dist`, `analogues` or `policy` differ; any slot family qualifies, including `shock:priced_in`, `shock:magnitude`, `edge:*:exists` and `edge:*:sign`. Runs only if step 4 left at least one item. One 500-run pass of `current_spec` and, per candidate s, one 500-run pass of `current_spec` with s put back to its `previous_spec` version, all on `Streams(current.seed)` (final effects only). The contribution of s to an item is how much reverting it changes that item's quantity: `|Δ p50_i|` for `median`, `|Δ W_i|` for `range`, and `|Δ (|p50_i| − |p50_j|)|` for `rank`, j being the traded-places node with the largest gap move in step 3. `cause_slot_id` is the candidate with the largest contribution (ties by slot ID), provided that contribution is at least a quarter of the item's matched change from step 3; otherwise `cause_slot_id` is `None`. It need not be one of the node's drivers.
  6. **Text.** `cause` is "{headline}: {slot label, first letter lowered} {phrase}." with the phrase taken from how the slot changed (new evidence, better supported, less certain, revised, updated), for example "{name} range narrowed: revenue share confirmed in a filing". With no named slot the reason is "model inputs were updated".
  7. **Order:** nodes by current rank (hub first); within a node `median`, `range`, `rank`. The UI's toast shows the first item, so the first item is the most affected name.
  - Cost: one matched pass at the current run count plus 500-run passes for the candidates, only when the inputs changed. Budgets in section 8.9. `sim.diff` is emitted after its `sim.snapshot`, so the picture never waits for the explanation.
- **`provenance(spec, snapshot, value_id, kb)`** resolves a value ID to its number, unit, drivers, the evidence behind those drivers' slots (quote, URL, title, tier, date) and the parameters involved.
- **Texts** (`why`, `watch`, `timeline`, `chapters`, labels) are produced by code templates keyed by shock class, edge type, role class and sign of the median; they contain entity names and value-ID tokens, never typed figures. Chapter windows are fixed: 0–0.25 "The news", 0.25–2.5 "After hours", 2.5–17 "Asia trades", 17–23.5 "US opens", 23.5–71.5 "Days 2–3", 71.5–167.5 "Week 1", 167.5–720 "Weeks 2–4".
- **Consistency flag:** if the mean of `shock:priced_in` exceeds 0.5 and the hub's `|effect p50|` at the first close exceeds twice its baseline half-width there, add the flag `priced_in_conflict` to the hub. Phase 1 flags only.

### 8.8 Parameters: fitted versus hand-set

| Name | Phase 1 source | Default (prior) | Note |
|---|---|---|---|
| `beta_market`, `beta_theme`, `idio_vol_daily`, `vol_ewma_annual` per node | **Fitted** from prices (builder A) | none | In `MarketState` |
| Event-class `z` statistics | **Fitted** from seed events (computed in 8.2) | fallback in 8.2 | Small samples give fat tails by design |
| `kappa_supplier` | **Fitted** on hub-move days, shrunk to prior | normal(0.8, 0.5) | Pass-through per unit of `e^α` |
| `kappa_customer` | **Fitted**, shrunk | normal(0.4, 0.4) | |
| `kappa_rival` | **Fitted**, shrunk | normal(0.3, 0.4) | Sign comes from the sign slot |
| `phi_theme:{hub}`, `phi_theme_pooled` | **Fitted**, shrunk to pooled | normal(0.3, 0.2) | Theme move per unit of hub move |
| `theme_vol_daily` | **Fitted** | none | |
| `exposure_alpha` | Prior | point 0.5 | Concavity of `h(e) = e^α` |
| `delta_hop` | Prior | normal(0.5, 0.1) | Per-hop decay |
| `kappa_rev` | Prior | lognormal(median 1.5, sigma 0.5) | Share-price change per unit of revenue change |
| `class_return_multiplier:key_person_departure` | Prior | point 0.5 | Key-person shocks pass mostly through the theme |
| `class_return_multiplier:customer_spend_cut` | Prior | point 0.0 | |
| `m_ref` | Prior | point 0.20 | Reference cut size for scaling |
| `kernel_gamma` | Prior | point 1.0 | |
| `shrink_kappa0` | Prior | point 5.0 | |
| `tau_immediate_h`, `k_immediate` | Prior | 0.75, 1.0 | |
| `tau_next_session_h`, `k_next_session` | Prior | 1.5, 1.0 | |
| `tau_drift_h`, `k_drift` | Prior | 72.0, 1.2 | |
| `lambda_policy` | Prior | point 0.5 | |
| Base-rate policy table | Prior | section 8.6 | |
| `action_trim_cut`, `action_counter_raise` | Prior | 0.10, 0.05 | Action library magnitudes |
| `recalibration` | Prior | point 1.0 | Fitted from the ledger in Phase 2 |
| Priced-in fraction | Prior Beta(mean 0.05, n_eff 10) | | Research can tighten it |

Every prior is listed with its rationale in `engine/DECISIONS.md` and is exposed in the UI's provenance as "assumed, not fitted".

### 8.9 Determinism and performance

- `seed = int(sha256(spec.input_hash + ":" + stage + ":" + str(n_runs)).hexdigest()[:15], 16)`. Sub-streams come from `numpy.random.SeedSequence(seed).spawn(...)` in a fixed order, so adding a draw later does not reorder existing ones.
- `simulate` with the same spec, stage and run count returns identical numbers on any machine.
- Because `input_hash`, stage and run count all enter the seed, two snapshots of one run never share random numbers. Nothing may decide that a number "changed" by comparing two snapshots directly; `diff` re-simulates the earlier spec on the later snapshot's seed and run count (section 8.7, DECISIONS P15). The seed rule itself does not change.
- Budgets: 2,000 runs under 0.5 s; 10,000 runs under 2 s; `coverage` under 3 s for a 42-node spec; `diff` of a 42-node spec with 12 changed slots under 0.5 s against a 2,000-run snapshot and under 1 s against a 10,000-run snapshot (a final-effects-only pass of the fixtures takes about 10 ms at 2,000 runs and 40 ms at 10,000); `diff` of two snapshots of the same spec under 10 ms.
- `engine.version = "0.1.0"`.

---

## 9. Research layer (builder C)

Code orchestrates; models fill slots. The orchestrator owns ordering, budgets, deadlines, deduplication and every emitted event. It reaches the knowledge base, engine and filings only through the injected protocols.

### 9.1 Run pipeline: `ResearchOrchestrator.run(request)`

| Step | Action | Events |
|---|---|---|
| 0 | Resolve mode; set budget | `run.started` |
| 1 | Structure the shock (9.3) | `shock.parsed` |
| 2 | `engine.build_spec`; `kb.save_spec`; `engine.simulate(v0, n = v0_runs)`; `kb.save_snapshot` | `sim.snapshot` (v0, `preliminary = true`) |
| 3 | `engine.coverage(spec)` | `slot.status` |
| 4 | Round 1: plan; run sub-agents concurrently; fetch, extract, verify, score; merge fills into a new spec version; write verified edges back with `kb.upsert_edge` | `agent.status`, `evidence.added`, `edge.updated`, `player.policy`, `slot.status` |
| 5 | `engine.simulate(v1, n = v0_runs, previous = v0)`; `engine.diff(spec_v0, v0, spec_v1, v1)` | `sim.snapshot` (v1), `sim.diff` |
| 6 | Gap round: `engine.coverage` on the new spec; if any open slot has `voi ≥ 0.05` and budget remains, plan and run once more for those slots only | as round 1 |
| 7 | `engine.simulate(final, n = final_runs, previous = v1)`; `engine.diff(spec_v1, v1, spec_final, final)`; `kb.ledger_append` | `sim.snapshot` (final, `preliminary = false`), `sim.diff` |
| 8 | Finish | `run.done` |

- The orchestrator keeps, next to each snapshot, the exact spec it was simulated from, and passes both to `engine.diff`. A `sim.diff` event is emitted after every snapshot except v0, with an empty `changes` list when nothing changed.
- Latency targets: `shock.parsed` under 3 s, v0 under 10 s, v1 at 60 to 90 s (live), final under 4 minutes.
- **Forked runs.** With `parent_run_id` set: load the parent's latest spec, apply `assumption_overrides` to the shock (and `shock.features`, `shock:magnitude`), keep all research slots, bump the spec version, and go straight to step 7. Events: `run.started`, `shock.parsed`, `sim.snapshot` (final), `run.done`. Target under 3 s.
- **No fixture and no credentials** for a question: steps 4 to 6 are skipped, the final snapshot carries the meta flag `research_skipped`, and every non-KB slot keeps its prior.
- **Failures.** A failed agent or source emits a recoverable `run.error` and the run continues with what it has. Exceeding the cost cap stops research and proceeds to step 7. Only a failure in steps 1, 2 or 7 is non-recoverable.
- **Ledger entry** at step 7: nodes at `us_sessions` 1, 5 and 21 for every node; `branch_probs` from the scenarios; `model_ids` and `model_cutoffs` from the role table; `resolution_rule = "hub_move_day:{hub_id}:3sigma"`.

### 9.2 Roles, models, tools, budgets

| Role | Model | Effort | Tools | Output (structured) | Budget |
|---|---|---|---|---|---|
| Structurer | `claude-sonnet-5-5` | low | none; the prompt carries the entity list and the shock templates | `StructuredShock` | 1 call, 2k output tokens |
| Planner | `claude-opus-5-5` | high | none; the prompt carries the coverage report | `Plan` | 1 call per round, 4k output tokens |
| Link researcher ×2 | `claude-sonnet-5-5` | medium | `edgar_search`, `edgar_fetch`, `kb_lookup`; web search only for slots tagged `recent` | `LeadBatch` | 8 tool calls, 60 s, about $0.40 |
| Analogue researcher ×1 | `claude-sonnet-5-5` | medium | `event_db_query`, `edgar_search`, `edgar_fetch`, web search | `AnalogueBatch` | 6 tool calls, 60 s, about $0.40 |
| Player profiler ×1 | `claude-sonnet-5-5` | medium | `kb_lookup` | `PolicyProposal` | 3 tool calls, 45 s, about $0.30 |
| Extractor | `claude-haiku-5-5` | low | none (document window in, JSON out) | `ExtractedClaims` | 1 call per document window, at most 30 windows per round |

- Gap round: at most 2 link researchers, 45 s deadline.
- Per question: hard cap `RIPPLE_COST_CAP_USD` (default 5.00), computed in code from token usage and a price table in `research/ripple_research/pricing.py`. Per agent: tool-call cap, wall-clock deadline, output-token cap. **Marginal-gain stop:** end an agent whose last three tool calls produced no new lead.
- **SDK rules.** Use the official `anthropic` Python SDK and its documented helpers; consult the current SDK documentation before writing calls and never guess a signature. Structured outputs through `output_config.format` (or the SDK's parse helper), not forced `tool_choice` (rejected on these models) and not the Citations feature. Client tools are declared with `strict: true` and `tool_choice` left at `auto`. Adaptive thinking; effort set explicitly per role through `output_config.effort`. No `temperature`, `top_p`, `top_k` or `budget_tokens`. Server web tools, where used, are `web_search_20260209` and `web_fetch_20260209` with `max_uses`. Always check `stop_reason` before reading content; treat `refusal` and `max_tokens` as typed failures of that agent. Enable the server-side refusal fallback in its default mode for the Opus and Sonnet calls and record that choice in `research/DECISIONS.md`. Stable system prompts and tool lists are cached; volatile content goes last.
- One `LLMBackend` protocol inside the research package with two implementations: `LiveBackend` (Anthropic SDK) and `ReplayBackend` (fixtures). Everything above the backend is identical in both modes.

**Internal structured outputs (research-private Pydantic models):**

- `StructuredShock {shock_class, target_name, onset, successor | null, magnitude | null, notes[]}`.
- `Plan {assignments: [{agent_role, slot_ids[], guidance}]}`.
- `LeadBatch {leads: [{slot_id, url, section_hint, reason}]}`.
- `AnalogueBatch {events: [{company, yf_symbol, event_date, features{}, source_url, quote}]}`.
- `PolicyProposal {rows: [{bucket, probs[3], rationale, precedent}]}`.
- `ExtractedClaims {claims: [{slot_id, quote, value | null, unit, period | null, subject, object | null}]}`.

No model output contains a number that reaches the UI unverified: exposure values are accepted only when code finds them inside a verified quote; analogue returns are computed by `kb.add_event`; policy probabilities are categorical choices that code blends with base rates.

### 9.3 Prompt outlines

- **Structurer.** System: role; the two shock classes with their fields and allowed values; the universe as `entity_id, names, aliases`; instruction to map the question to one class and one target, to state assumptions instead of asking, and to answer `unsupported` if neither class or no universe company fits. User: the question. Code then resolves `target_name` with `kb.resolve_entity`, fills `title`, `category`, `features`, `priced_in_prior = 0.05`, and the assumption controls (9.4). In offline mode a rule-based parser replaces the model: alias match for the company; key-person keywords (`ceo`, `chief executive`, `founder`, `leaves`, `left`, `resigns`, `steps down`, `departure`); spend-cut keywords (`cut`, `cuts`, `reduce`, `slash`, with `capex`, `spending`, `spend`, `orders`) and the first percentage as the magnitude (default 0.20).
- **Planner.** System: role; rules (assign disjoint slot sets; only slots with status `open`; at most the listed agents; prefer filings; no prose). User: the coverage report as a table of `slot_id, kind, label, confidence, age_days, voi`, the shock, and the round number. Code validates the plan (disjointness, ownership, known slot IDs) and repairs violations by dropping them.
- **Link researcher.** System: role; tool descriptions; "find the filing passage that states this relationship or its size; return leads, not conclusions; prefer the latest annual filing of either company; stop when each slot has two leads or the budget ends". User: the owned slots with both company names, CIKs, the current value and evidence, and guidance from the plan.
- **Analogue researcher.** System: role; "propose dated historical events of this class at comparable companies, each with a filing or company source and a verbatim quote; tag the listed features; do not state returns". User: the shock, the feature keys and allowed values, and the events already in the database.
- **Player profiler.** System: role; the player card, the three actions with definitions, the three severity buckets; "give a probability for each action in each bucket with a one-sentence rationale and a precedent; probabilities sum to 1". User: the shock, member companies, and their disclosed dependence on the hub from `kb_lookup`.
- **Extractor.** System: role; claim schema; "copy quotes exactly from the text; one claim per quote; give the value only if the number is inside the quote". User: the slot descriptions and one document window.

### 9.4 Assumption controls

| Shock class | Key | Label | Options (first is default unless the question says otherwise) |
|---|---|---|---|
| `key_person_departure` | `onset` | "CEO leaves" | `sudden` "Suddenly", `planned` "As planned" |
| | `successor` | "Successor" | `insider` "Insider", `outsider` "Outsider" |
| `customer_spend_cut` | `magnitude` | "Cut size" | `0.10` "10%", `0.20` "20%", `0.30` "30%" |
| | `onset` | "Announced" | `sudden` "Suddenly", `planned` "Guided ahead" |

Categories: "Leadership shocks", "Spending shocks". Titles: "What if {short_name}'s CEO left?", "What if {short_name} cut spending by {magnitude}?" (the title's percentage is the user's own assumption, echoed).

### 9.5 Tools (client-side, implemented in research over injected protocols)

| Tool | Input | Behaviour |
|---|---|---|
| `edgar_search` | `query`, `forms[]`, `company` | `FilingSource.search`; results cached in `query_ledger` by normalised query (lowercase, collapsed whitespace, sorted terms); a repeat returns the cached result and still counts against budget |
| `edgar_fetch` | `url`, `find` | `FilingSource.fetch` (cached by URL); returns up to three 3,000-character windows around `find` |
| `kb_lookup` | `entity`, `counterparty` | Current edges and evidence quotes between the two |
| `event_db_query` | `shock_class` | Events already in the knowledge base |

### 9.6 Extraction, verification, confidence, merge

Pins P19 (claim IDs), P21 (one scorer and normaliser in contracts) and P22 (merge and write-back fixed point) in DECISIONS.md refine this section and win where they differ.

1. **Fetch and snapshot.** Each lead's URL is fetched once; the text is stored with `kb.add_document` (content hash, tier from the source: `sec.gov` is `filing`; a company's own domain is `company_ir`; anything else is `news`).
2. **Extract.** Windows of at most 12,000 characters around mentions of the two entities' names and aliases go to the extractor with the owned slot descriptions.
3. **Verify (deterministic, three checks).** (a) The quote, normalised as in section 6.2, is a substring of the normalised snapshot; `span_start` and `span_end` are located in the stored text. (b) If the claim has a value, the number parsed from the quote by code (percent, "one-fifth"-style words are not accepted) equals it within 0.0005 as a fraction. (c) Subject and object resolve to the slot's entities by alias match within the quote or within 600 characters either side of it. Outcome: `exact` if all hold; `partial` if (a) and (c) hold and the claim has no value (existence evidence); `failed` otherwise. Failed claims are emitted as `evidence.added` with `accepted = false` and are not stored.
4. **Score (code, not a model).** `score_s = tier × recency × match`: tier weights filing 0.95, company_ir 0.90, vendor 0.70, news 0.60, inference 0.30, human 0.98; `recency = 0.5^(age_months / half_life)` with half-life 12 months for exposure and existence and 1 month for priced-in news, age measured from `published_at`; `match` 1.0 for exact and 0.6 for partial. Evidence items sharing an `origin_key` (document `sha256`, or the registrable domain plus publication date for news) collapse to the best one. `confidence = 1 − Π(1 − score_s)`. `n_eff = 2 + 60 × confidence`.
5. **Merge into slots.**
   - `edge_exposure`: mean is the confidence-weighted mean of verified values; the Beta uses the new `n_eff`. If two verified values differ by more than 0.05, keep both, use their mean and halve `n_eff` (conflict widens).
   - `edge_exists`: `p = max(prior p, confidence)` when existence evidence verifies.
   - `priced_in`: unchanged in Phase 1 unless a verified claim of unit `text` supports "already expected"; then mean 0.30, `n_eff` 10. Otherwise it stays `unfilled`.
   - `analogue_set`: each proposed event with a verified quote is passed to `kb.add_event`, which computes its reactions; its ID joins the set. Confidence `min(1, n / 30)`.
   - `player_policy`: validate (three rows, probabilities sum to 1 within 0.01), blend with the base rate using `lambda_policy`, set `source = blend`, confidence 0.5.
   - Status becomes `filled` when confidence rose or evidence was added, `unfilled` when an assigned slot ends the round with nothing verified.
6. **Write-back.** For each edge whose exposure or existence slot changed with verified evidence: `kb.upsert_edge` with the new values, `recorded_at = now`, evidence IDs appended. Emit `edge.updated`.

### 9.7 Offline mode and fixtures

Offline mode replays recorded model outputs through `ReplayBackend` and runs **everything else for real**: fetch (from fixture documents), extraction parsing, verification, scoring, merge, simulation, ledger. Quotes in fixtures therefore must verify against the fixture documents.

```
research/fixtures/<scenario_id>/
  manifest.json
  docs/<sha256>.txt
```

`manifest.json`:

```json
{
  "scenario_id": "nvda_ceo_departure",
  "shock_class": "key_person_departure",
  "target_id": "nvda",
  "example_questions": ["What if Nvidia's CEO left?"],
  "recorded_with": "hand-authored",
  "calls": [
    {"key": "planner:1:0", "role": "planner", "model": "claude-opus-5-5", "delay_ms": 2500, "output": {"assignments": []}},
    {"key": "link_researcher:1:0", "role": "link_researcher", "model": "claude-sonnet-5-5", "delay_ms": 21000,
     "steps": [{"delay_ms": 3000, "state": "searching", "detail": "Searching annual filings for customer concentration"}],
     "output": {"leads": []}},
    {"key": "extractor:1:4be02d6f7a8899c0:0", "role": "extractor", "model": "claude-haiku-5-5", "delay_ms": 900, "output": {"claims": []}}
  ],
  "documents": [
    {"url": "https://www.sec.gov/Archives/edgar/data/...", "sha256": "...", "title": "...", "publisher": "SEC EDGAR", "form_type": "10-K", "tier": "filing", "published_at": "2026-02-25"}
  ]
}
```

- Call keys: `{role}:{round}:{index}` and, for the extractor, `extractor:{round}:{doc sha256[:16]}:{window index}`. `steps` are optional progress updates emitted as `agent.status` before the output. A missing key is a typed error naming the key.
- Fixture selection: the offline structurer's `(shock_class, target_id)` picks the scenario directory. No match means the no-research path of 9.1.
- `RIPPLE_REPLAY_SPEED` multiplies every delay (0 in tests; 1 for demos; delays are authored so v1 lands at about 25 s and final at about 60 s).
- `RIPPLE_RECORD_FIXTURE_DIR`, in live mode, writes the same format from real calls, so better fixtures can be recorded once credentials exist. Secrets and request headers are never written.
- **Two fixtures ship:** `nvda_ceo_departure` and `msft_capex_cut` ("What if Microsoft cut data-center spending by 20%?"). Each has a planner call, two link researchers, the analogue researcher, the player profiler, extractor calls for at least six real SEC or company documents, one gap-round researcher, at least one claim that fails verification (to show rejection in the log) and at least one inferred edge that becomes confirmed. Because no credentials exist yet, builder C authors them by hand from real documents fetched during the build; `recorded_with` says so. Fixture documents are SEC filings or company-published reports only.

---

## 10. API and UI (builder D)

### 10.1 Server

FastAPI application factory `ripple_app.main:create_app(settings)`. On startup it builds one container: `kb = ripple_data.open_kb(settings)`, `filings = ripple_data.open_filing_source(settings)`, `engine = ripple_engine.create_engine()`, `orchestrator = ripple_research.create_orchestrator(kb, engine, filings, settings)`. With `RIPPLE_USE_FAKES=1` it uses `InMemoryKB`, `FakeEngine`, `FakeFilingSource` and the app's own fixture orchestrator instead. These four factory names are binding on builders A, B and C.

**Run manager.** `POST /api/runs` inserts a `run` row, starts an asyncio task that iterates `orchestrator.run(request)`, appends each event to `run_event` and publishes it to in-memory subscribers. An SSE client first receives stored events with `seq` greater than `Last-Event-ID` (or `?after=`), then live ones. The manager updates `run.status`, `stage`, `n_runs` and `cost_usd` from events. Unhandled errors become a non-recoverable `run.error`. At most two runs execute at once; a third request gets 429.

| Method and path | Purpose | Response |
|---|---|---|
| `GET /api/health` | Liveness and mode | `{status, research_mode, pipeline_version, contract_version, entities, edges, prices_as_of}` |
| `GET /api/config` | UI bootstrap | `{research_mode, example_questions[], universe_size, iv_source, price_source, killtest_verdict}` |
| `GET /api/entities` | Universe | `Entity[]` |
| `GET /api/entities/{entity_id}` | One company with its current edges and evidence | `{entity, state: MarketState, edges: Edge[], evidence: Evidence[]}` |
| `POST /api/runs` | Start a run; body `{question, parent_run_id?, assumption_overrides?}` | 202 `{run_id}` |
| `GET /api/runs?limit=` | Recent runs | `RunSummary[]` |
| `GET /api/runs/{run_id}` | Summary | `RunSummary` |
| `GET /api/runs/{run_id}/events` | SSE stream (section 4.8) | `text/event-stream` |
| `GET /api/runs/{run_id}/snapshots/{version}` | A snapshot; `version` may be `latest` | `Snapshot` |
| `GET /api/runs/{run_id}/values/{value_id}?version=` | Provenance of one number | `ValueProvenance` |
| `GET /api/evidence/{evidence_id}` | One evidence item | `Evidence` |
| `GET /api/documents/{doc_id}/excerpt?start=&end=` | Stored text around a quote, 400 characters of context either side | `{before, quote, after, document: Document}` |
| `GET /api/ledger?limit=` | Forecast ledger | `{chain_ok: bool, entries: LedgerEntry[]}` |
| `GET /api/killtest` | Kill-test report | contents of `kill_test.json`, or 404 |
| `GET /` and static files | The UI from `app/web/` | |

Errors use `{error: {code, message}}` with 400, 404, 409, 429 or 500. An unsupported question is accepted with 202 and its run ends with a non-recoverable `run.error` of code `unsupported_question`, whose plain-language message the UI shows as a toast. The server binds to 127.0.0.1 only and has no authentication in Phase 1.

### 10.2 Frontend structure

`app/web/index.html`, `app/web/styles/*.css` (tokens, shell, cards, chart, network, drawer, dock), `app/web/js/*.js`. The CSS variables, class names, markup structure, sizes and motion of `ui-reference.html` are carried over unchanged; its script is split into modules and its fake model is deleted.

| Module | Responsibility |
|---|---|
| `main.js` | Boot, wiring, animation frame loop |
| `store.js` | Single state object: playhead, playing, speed, selection, run, snapshot, research log |
| `api.js`, `sse.js`, `sse-parse.js` | REST calls; `EventSource` handling with resume; payload parsing |
| `time.js` | `T(u) = 720 × u^2.2` and its inverse, `human`, `wallOf`, `inTime`, `rel`, exactly as in the reference |
| `interpolate.js` | Linear interpolation of a series between grid points at any `t_hours` |
| `values.js` | Value-ID resolution against the snapshot; `TextTemplate` rendering |
| `format.js` | `pct`, `pctSup`, `money`, colour by sign, as in the reference |
| `chart.js` | Band-and-line chart (hero and drawer) |
| `list.js` | "Most affected" |
| `layout.js`, `network.js` | Ring layout and network rendering |
| `players.js` | "Who is deciding" |
| `timeline.js` | "What happens, in order" |
| `research-log.js` | Research log card |
| `drawer.js`, `provenance.js` | Company and player drawers; number provenance |
| `dock.js`, `keyboard.js`, `toast.js`, `sidebar.js`, `ledger.js` | Playback dock, shortcuts, toasts, navigation and recent runs, Track record view |

**Arithmetic the UI may do:** interpolate between grid points; multiply a percentage by a market value; sum and count across nodes; format. Nothing else. Every rendered figure sits in an element with `data-vid`.

### 10.3 Mapping snapshot fields to UI components

| UI component (reference) | Fed by |
|---|---|
| Breadcrumb and title | `meta.category`, `meta.title` |
| Meta line "N simulated runs · Next 30 days · Built from N sources" | `n_runs`, `meta.horizon_days`, `meta.n_sources`; a "Preliminary" chip (reusing `.ws` styling) while `preliminary` is true |
| Assumption segmented controls | `shock.assumptions` from `shock.parsed`; a change posts a forked run with `parent_run_id` and `assumption_overrides`; the toast reads "Re-ran {n_runs} simulations · {option labels}" |
| Stat "Market value moved" | Σ over reached nodes of `mcap_usd × effect.p50(t) / 100`; subtitle "Across all N companies" |
| Stat "Companies reached" | Count of non-hub nodes with `t ≥ onset_hours`; "Next: {name} in {time}" from the smallest future onset |
| Stat "Biggest mover after {hub}" | Reached non-hub node with the largest `|effect.p50(t)|` |
| Stat four | With `baseline.source = proxy_ewma_realised`: label "Usual monthly range", value `±baseline.half_width_80[final]`, subtitle "{hub} · volatility proxy, not options data". With `options`: the reference wording |
| Hero chart | Hub `effect.p50` as the line; `effect.p10`–`p90` as the "8 in 10 runs" band; dashed lines at `±baseline.half_width_80[final]`, legend "Usual range (proxy)" or "Options range" by source; x positions `U(t_hours)`; hover tooltip shows the chapter tag, median and band at the hovered time |
| Hero figure and caption | `effect.p50(t)`; "since {meta.clock_label}"; market value from `mcap_usd` |
| Insight line | Compares hub `effect.p50[final]` with `baseline.half_width_80[final]`, same two sentence forms as the reference, with "the usual range" replacing "the options market" under the proxy |
| "Now" strip | The chapter containing t: `tag` and rendered `text` |
| "Most affected" | Non-hub nodes ordered by `rank`; first 8 shown, "Show all N companies"; row value `effect.p50(t)`, "in {time}" before `onset_hours`, "Reacting…" while `|value| < 0.05`; bar scaled to the largest `|effect.p50[final]|`; a small up or down marker when `rank` differs from `rank_prev` |
| "How the shock spreads" | Hub at the centre; the 12 highest-ranked non-hub nodes plus any `via` ancestors; ring 1 for hop 1, ring 2 for hop 2 or more; angle by grouping children near their `via` parent; node radius from `mcap_usd` (clamped 15–36); one curve per node from its `via` parent; travelling dot between the parent's and the node's onset; edge solid when its exposure slot's confidence is 0.75 or more, dashed when lower or inferred, pulsing while its slot is `researching` (from `slot.status`); fills, labels and tooltips as in the reference |
| Avatars | Company logos from `app/web/assets/logos/` as described in its `manifest.json` (per entity: file, background colour, scale, source). Logo on its background inside the circle, as in `docs/ui-reference.html`, in every avatar: list rows, network nodes (logo badge inside the node, coloured ring shows the move, faded until reached), drawers, chips, event table. Fallback when an entity has no manifest entry or the image fails to load: initials on a hue-tinted background, hue from a stable hash of `entity_id`. Logos are served as static files, never inlined as base64 in modules |
| "Who is deciding" | One row per `players[]` entry; state "Waiting" before the first move, "Acting" between moves, "Decided" from `decision_t_hours`; subtitle is the current move's text |
| "What happens, in order" | `timeline[]`; columns When (`wallOf`, relative time), What (rendered text), Kind (same colours), Who (`entity_id` or player); click jumps the playhead and opens the drawer |
| Research log (new card, below the timeline, same `.card` and `.tbl` styles) | Rows from `agent.status`, `evidence.added` (quote excerpt, accepted or rejected, link to the source URL), `edge.updated`, `sim.diff` (rendered `cause`); columns When, Finding, Kind, Source |
| Company drawer | Name, role, ticker; live figure `effect.p50(t)`; small chart; "How the shock gets here" chain by following `via_id`; "When it reacts" from `onset_hours`; "Expected by day 30" median with `p10`–`p90`; a line "With everyday noise: {total.p10} to {total.p90}"; "Market value"; "How sure we are" meter from `confidence_level`; "Why it moves" and "What to watch" from the templates; "Where these numbers come from": the `drivers` list, each with its share and, when evidence exists, the quote, source title and link (fetched through the values and excerpt endpoints); "Jump to when it reacts" |
| Player drawer | "Right now", "What it sees" (`player.sees`), "What it chose across {n_runs} runs" from `histogram`, with each choice's scenario line "{hub}: {scenario.hub_p50_final}"; "Its moves in this run" from `moves`; the fixed closing note about AI players never setting prices |
| Dock, scrubber, speed, restart, keyboard | Unchanged; pips at chapter starts |
| Sidebar "Recent what-ifs" | `GET /api/runs`; live dot while running; subtitle "Running · {n_runs} runs" or the date; click loads that run's latest snapshot |
| Search box | Enter posts a new run; ⌘K focuses; the placeholder uses an example from `/api/config` |
| Nav "Track record" | Ledger table (When, Question, Runs, Mode, Hash prefix, chain status) and the kill-test verdict line |
| Nav "Sources" and the "Sources" pill | Drawer listing all evidence of the current run grouped by document |
| Nav "Companies", "Alerts", "Share", bell | Toast "Not in this build" |
| Sidebar footer | "Research prototype. Prices from Yahoo Finance (unofficial). Ranges use a volatility proxy, not options data. Not investment advice." In offline mode it adds "Research replayed from recorded sources." |

**Snapshot transitions.** On each `sim.snapshot` the playhead, selection and play state are kept; series tween to the new values over 600 ms; a toast shows the first `sim.diff` cause. While no snapshot exists (first seconds), cards show the reference's empty states.

---

## 11. Cross-cutting behaviour

- **Modes.** `GET /api/health` reports the resolved research mode. Offline mode needs no credentials and no network once `var/ripple.db` exists. Building the database needs network once for prices (no credentials).
- **Costs.** Each LLM call logs tokens and dollars; `run.done.cost_usd` is the sum; offline runs report 0.
- **Provenance guarantee.** A test in each of engine, research and app asserts that no user-visible number originates in a model output: engine texts contain no digits outside value-ID tokens; research stores a value only when verification is `exact`; the app renders figures only through `values.js`.
- **Public-repository hygiene.** Not committed: `var/`, `.env`, price bars, logs, any API key. Committed: seed edges, quotes, trimmed public filings, fixtures, reports.

---

## 12. Work packages

### 12.0 Package 0: bootstrap (before the others; coordinator or one short agent)

- **Owns:** root files, `contracts/`, `tools/`, `.github/`.
- **Does:** `pyproject.toml` (dependencies of section 2 pinned exactly, hatchling with the five package paths, console scripts `ripple = ripple_app.cli:main`, `ripple-data = ripple_data.cli:main`, `ripple-engine = ripple_engine.cli:main`, `ripple-research = ripple_research.cli:main`; ruff, mypy, pytest and coverage configuration per section 3); `uv.lock`; `Makefile`; `.env.example`; `.gitignore` rewritten without comments and with `var/` added; CI workflow; `tools/check_no_comments.py` with tests; `contracts/ripple_contracts/` exactly as section 4, including `testing/`; an empty `__init__.py` and `py.typed` in each of the four builder packages; root README.
- **Acceptance:** `make setup && make check` green on the empty skeleton; the example of section 4.7 validates as a `Snapshot` in a contracts test; `InMemoryKB` satisfies `KnowledgeBase` and `FakeEngine` satisfies `Engine` under mypy; `FakeEngine.simulate` output validates for both shock classes; the comment check fails on a planted comment and a planted docstring in its own tests.

### 12.1 Package A: `data/` (ingestion, knowledge base, kill test)

- **Inputs:** sections 3, 4, 5, 6, 7. Network: EDGAR and yfinance.
- **Outputs:**
  - `ripple_data.open_kb(settings) -> KnowledgeBase` (`SqliteKB`) and `ripple_data.open_filing_source(settings) -> FilingSource` (`EdgarClient`).
  - `ripple_data/sources/`: `yfinance_source.py` (`MarketDataSource`), `edgar.py`.
  - `ripple_data/returns.py` (market model, abnormal returns, EWMA), `market_state.py`, `events.py`, `killtest/` (hub days, predictions, metrics, bootstrap, report), `seed_loader.py`, `ledger.py`, `schema.sql`.
  - CLI `ripple-data`: `build [--offline] [--refresh-prices]`, `verify-seed`, `killtest`, `stats`.
  - `data/seed/` complete: 42 entities, about 150 edges with claims and document snapshots, at least 27 events, priors.
  - `data/reports/kill_test.md` and `.json` from a real run.
- **Stubs until others land:** none needed; this package depends only on contracts.
- **Acceptance tests (no network):**
  - Schema creates cleanly; every `KnowledgeBase` method round-trips contracts models.
  - Bitemporal: superseding an edge keeps history; an `as_of` query returns the earlier version.
  - Ledger: appending chains hashes; update and delete are refused by the database; `ledger_verify` detects a tampered row inserted through a raw connection in a copy.
  - Seed: `verify-seed` passes on the committed seed (every edge has evidence, every quote is found in its snapshot, every disclosed value equals the number in its quote, every `class_prior` edge matches the prior table and is flagged inferred).
  - Returns: on synthetic prices with known betas, estimates recover them within tolerance; property tests: abnormal returns are invariant to rescaling prices, EWMA variance is non-negative and matches a closed form for constant inputs.
  - Kill test: on a synthetic world where returns are generated by the model with known κ, the verdict is `PASS` and κ is recovered; on a world with no graph effect the verdict is not `PASS`; Spearman and NDCG match hand-computed cases; bootstrap is seed-stable.
  - EDGAR client: rate limiter never exceeds the configured rate (virtual clock); User-Agent is the configured string; cache prevents refetch; backoff on 429 (recorded responses).
  - `yfinance` adapter parses a recorded frame; the adapter module is the only place that imports `yfinance`.
- **Live checks run by hand and recorded in the README:** `ripple-data build` completes; `ripple-data stats` shows 42 entities, 130–170 current edges, at least 27 events with reactions, market state for all 42; `make killtest` writes the report with a verdict.
- **Done when:** the above, plus section 3.7. Report the kill-test verdict and numbers at hand-off.

### 12.2 Package B: `engine/` (simulation)

- **Inputs:** sections 3, 4, 7.1, 8.
- **Outputs:** `ripple_engine.create_engine() -> Engine` (`MonteCarloEngine`); modules `spec_builder.py`, `priors.py`, `sampling.py`, `base_reaction.py`, `theme.py`, `graph.py`, `timing.py`, `players.py`, `paths.py`, `quantiles.py`, `coverage.py`, `drivers.py`, `diffing.py`, `provenance.py`, `texts.py`, `scenarios.py`; CLI `ripple-engine simulate --spec <file> --stage final --runs 10000 --out <file>` and `ripple-engine build-spec --question-class ... --target ... --fake-kb`.
- **Stubs until others land:** `InMemoryKB` for `build_spec`; committed spec fixtures under `engine/tests/fixtures/` for both shock classes.
- **Acceptance tests:**
  - Contract: `simulate` output validates as `Snapshot` for both classes; every `TextTemplate` reference resolves through `provenance`; texts contain no digits outside value-ID tokens.
  - Property tests (`hypothesis`):
    1. Quantile ordering: `p05 ≤ p10 ≤ p25 ≤ p50 ≤ p75 ≤ p90 ≤ p95` at every grid point; `total` band contains the `effect` median.
    2. Determinism: same spec, stage and run count give identical snapshots; a different spec hash gives a different seed.
    3. Uncertainty monotonicity, relative to pass-through (DECISIONS P18, with the shock slots fixed as in the coverage reference pass per P23), on both fixtures and for any edge. The *edge-induced component* `X` of the destination's final effect is, run by run under common random numbers, the destination's final effect minus the same with that edge's `exists` draw set to 0. Its *relative spread* is `r(X) = sqrt(mean(X²)) / mean(|X|)` (1 for a constant; undefined, and the case skipped, when `X` is identically 0).
       - Loosening: lowering the edge's `exposure n_eff`, or lowering its `p_exists`, never lowers `r(X)` by more than 2% at 3,000 runs.
       - Tightening, which is how research expresses more confidence in the numbers (section 9.6): raising `exposure n_eff`, or raising `p_exists`, never raises `r(X)` by more than 2%.
       - `confidence` alone is a label: changing only a slot's `confidence` leaves every simulated number identical, and raising it never lowers any node's `confidence`.
       - The absolute 80% width is deliberately not constrained. Pass-through is concave in exposure (`e^α`, `α = 0.5`), so a less certain exposure has a lower expected pass-through, and a link that may not exist passes less on average; under a key-person shock the destination's range is mostly the hub's move times that pass-through, so its absolute width can shrink while the link's own share of the uncertainty grows.
    4. Zero shock: zero magnitude, or zero `R1` and `D`, gives zero effect everywhere.
    5. Sign: with all rival edges removed and positive κ, every supplier's median has the hub's sign for key-person shocks and is non-positive for spend cuts.
    6. Monotone exposure: raising one supplier edge's exposure mean never shrinks that supplier's `|median|`.
    7. Hop decay: on a chain graph, `|median|` is non-increasing with hop.
    8. Timing: every node's effect is exactly 0 before its onset; `F` is non-decreasing in t and bounded by 1.
    9. Scaling: doubling the spend-cut magnitude within the clip range doubles first-hop demand effects.
    10. Player: histogram shares sum to 1; with a policy of probability 1 on `hold`, results equal a run with no player; scenario probabilities equal histogram shares.
    11. VOI: values lie in [0, 1]; a `point` slot has VOI 0, in both slot families.
    12. Baseline: half-width is non-decreasing in t and scales linearly with volatility.
  - Coverage on both fixtures: at least one `edge:*` slot is opened; at least one `edge:*` slot has `voi ≥ 0.05`; no slot with `confidence ≥ 0.8` changes status; `shock:analogues` keeps the highest VOI of the shock family.
  - Convergence: on the fixtures, the 2,000-run and 10,000-run final medians of each of the top five nodes differ by less than `max(0.25, 0.025 × W)` points, where `W` is that node's final 80% effect width (`p90 − p10`) in the 10,000-run snapshot. The test also asserts that this tolerance is below the `diff` median threshold of section 8.7 for every node, so Monte Carlo noise between v1 and final never shows as a change.
  - Performance budgets of section 8.9, asserted with generous margins.
  - `diff` (section 8.7), on both fixtures:
    - No noise: for one spec simulated 21 times across stages and run counts (2,000 and 10,000), every pair gives `[]`.
    - No noise beside a real change: after changing one hub edge's exposure, no item appears for a node that the matched pair leaves unchanged (no path from that edge).
    - A narrowed range is reported when a slot's `n_eff` rises, and that slot is named as the cause.
    - Each of these changes, made alone and large enough to move the hub or a top-five node, yields at least one item and every item names the changed slot: `shock:priced_in`, `shock:magnitude` (spend cut), a hub edge's `exposure`, its `exists`, a rival edge's `sign`, and the player policy.
    - With two slots changed, each item names the one whose reverting moves that node more.
    - Stateless: a freshly created engine returns the same items as the instance that simulated both snapshots; `MonteCarloEngine` holds no spec memory.
    - A snapshot paired with a spec of another hash raises `InvalidSpecError`.
    - Every emitted item's `before` and `after` equal the published snapshots' values and move in the item's stated direction.
- **Done when:** the above, plus section 3.7, and `engine/DECISIONS.md` lists every prior with its rationale.

### 12.3 Package C: `research/` (agents and orchestration)

- **Inputs:** sections 3, 4, 9. EDGAR may be read by hand during the build to author fixtures (through a throwaway use of `httpx` with the generic User-Agent at no more than 8 requests per second; not through tests).
- **Outputs:** `ripple_research.create_orchestrator(kb, engine, filings, settings) -> Orchestrator`; modules `orchestrator.py`, `fork.py`, `structurer.py`, `offline_parser.py`, `planner.py`, `agents/link.py`, `agents/analogue.py`, `agents/player.py`, `extractor.py`, `tools.py`, `verify.py`, `normalise.py`, `confidence.py`, `merge.py`, `budget.py`, `pricing.py`, `backends/live.py`, `backends/replay.py`, `backends/record.py`, `prompts/*.md` loaded as text, `events.py`; the two fixtures; CLI `ripple-research run "<question>" [--offline] [--jsonl <file>]`.
- **Stubs until others land:** `InMemoryKB`, `FakeEngine`, `FakeFilingSource`. The fixtures use real company IDs from section 6, so they also work against the real knowledge base.
- **Acceptance tests (no network, no credentials):**
  - Offline end to end for both fixtures with `replay_speed = 0`: event order is exactly `run.started`, `shock.parsed`, `sim.snapshot` (v0), `slot.status`, …, `sim.snapshot` (v1), `sim.diff`, …, `sim.snapshot` (final), `sim.diff`, `run.done`; `seq` is gapless; every event validates; at least one `evidence.added` is rejected and at least six are accepted; a ledger entry exists.
  - Unknown-fixture question in the universe: no-research path, `research_skipped` flag, `run.done`.
  - Unsupported question: typed error, no events after `run.error`.
  - Forked run: only the four events of section 9.1; research slots identical to the parent's.
  - Verification: table-driven cases for normalisation, substring spans, number parsing (percent forms, decimals, thousands separators, rejected word forms), entity resolution; property test that any exact substring of a document verifies and any quote with one altered digit fails.
  - Confidence: property tests: result in [0, 1]; adding an independent source never lowers it; duplicate origins do not raise it; older evidence never scores higher; matches hand-computed cases.
  - Merge: conflict widening halves `n_eff`; policy blending renormalises to 1; slot ownership violations in a plan are dropped.
  - Budgets: an agent stops at its tool cap, at its deadline (virtual clock) and on the marginal-gain rule; the run stops research at the cost cap and still finishes.
  - Query ledger: a normalised duplicate query hits the cache and still counts.
  - Live backend: request construction is tested against a stub transport (model IDs, effort, structured-output schema, no forbidden parameters); no real call.
  - Recording: live-mode recorder output loads in `ReplayBackend` (using the stub transport).
- **Done when:** the above, plus section 3.7. Report the fixtures' sources at hand-off.

### 12.4 Package D: `app/` (API server and web UI)

- **Inputs:** sections 3, 4, 10, `docs/ui-reference.html`.
- **Outputs:** `ripple_app` (`main.py`, `container.py`, `run_manager.py`, `run_store.py`, `sse.py`, `routes/*.py`, `fixture_orchestrator.py`, `logging.py`, `cli.py` with `ripple serve`); `app/web/` per section 10.2; `app/package.json`, lockfile, eslint config; a committed event-log fixture `app/tests/fixtures/run_nvda.jsonl` generated from `FakeEngine` and `InMemoryKB` by the fixture orchestrator.
- **Stubs until others land:** `RIPPLE_USE_FAKES=1` runs the whole app on `InMemoryKB`, `FakeEngine` and the fixture orchestrator, which emits the full event sequence of section 9.1 with short delays.
- **Acceptance tests:**
  - API (FastAPI test client, fakes): every endpoint returns its documented model; error shapes; an unsupported question ends its run with `run.error` code `unsupported_question`; 429 on the third concurrent run.
  - SSE: events arrive in order with correct `id` and `event` fields; reconnect with `Last-Event-ID` resumes without loss or duplication; a late subscriber to a finished run receives the full log and the stream closes.
  - Run store: events persist; a server restart serves finished runs from the database.
  - Container: with fakes off and the real packages importable, `create_app` wires the four factories (tested with monkeypatched factories).
  - Frontend unit tests (`node --test`): `time`, `interpolate`, `values` (every grammar form, template rendering, unknown ID handling), `format`, `layout` (no overlapping nodes for 13 and for 25 nodes; children placed nearest their parent), `sse-parse`.
  - Static checks: `index.html` has no inline script or handler; no module exceeds 300 lines; eslint clean.
  - Browser check, done by hand with the fakes and recorded in the README with screenshots under `app/docs/`: side-by-side with `ui-reference.html` at 1440×900, the shell, cards, chart, network, drawer and dock match in layout, colour, type and motion; play, pause, scrub, speed, restart, arrow keys, space, escape, ⌘K, row and node selection, both drawers, assumption toggles (forked run) and "Show all" work; a new snapshot arriving mid-playback keeps the playhead; every figure on screen has a `data-vid`; clicking a figure in the company drawer shows its quote and source link.
- **Done when:** the above, plus section 3.7.

---

## 13. Integration

### 13.1 Order

1. **Bootstrap** lands and is committed.
2. **A, B, C, D run in parallel.** Each finishes against fakes, passes `make check`, and passes its review. The coordinator commits each package separately.
3. **Join 1 (data + engine):** `ripple-data build`, then `build_spec` and `simulate` for "Nvidia CEO" and "Microsoft cuts 20%" against the real knowledge base. Fix only mismatches against this spec; the spec decides who is wrong.
4. **Join 2 (+ research):** `ripple-research run "What if Nvidia's CEO left?" --offline` against the real knowledge base and engine. Fixture slot IDs must exist in the real graph; if an edge ID in a fixture is absent from the seed, the seed gains the edge (with evidence) or the fixture drops it.
5. **Join 3 (+ app):** `make run` with `RIPPLE_USE_FAKES` unset.
6. **Kill test** verdict reviewed (section 7.4).
7. Full acceptance checklist below, then a final review of the whole repository.

Integration changes are made by the coordinator or a single integration agent, one package at a time, never by two agents in the same directory.

### 13.2 End-to-end acceptance checklist

Environment: no Anthropic credentials set.

1. On a fresh clone, `make setup && make check` is green; CI is green on GitHub.
2. `make run` builds the knowledge base (first run needs network for prices) and serves `http://127.0.0.1:8787`.
3. `GET /api/health` reports `research_mode = offline`, 42 entities, 130–170 edges.
4. Asking "What if Nvidia's CEO left?": the title appears within 3 s; a preliminary picture within 10 s with ranges, ranking, network, one player and the timeline; research log rows stream in; a second picture arrives with a "what changed" toast and at least one rank or range change; the final picture arrives with 10,000 runs and the Preliminary chip disappears.
5. Playback, scrubbing, drawers, keyboard shortcuts and "Show all" behave as in the reference.
6. Switching "Suddenly" to "As planned" re-runs in under 3 s and visibly changes the numbers.
7. In the TSMC drawer, the revenue-share driver shows a verbatim quote and a working link to the SEC filing; the excerpt endpoint returns the quote in context.
8. Every figure on screen has a `data-vid`, and `GET /api/runs/{id}/values/{vid}` resolves each one sampled (script-checked for all figures in the hero, list and one drawer).
9. The fourth stat, chart legend and footer label the range as a volatility proxy.
10. "What if Microsoft cut data-center spending by 20%?" runs the second fixture end to end.
11. "What if Apple's CEO left?" (no fixture) returns a knowledge-base-only result flagged as such.
12. "What if oil hits $120?" is refused with a plain-language message.
13. Track record shows one ledger entry per finished run, `chain_ok = true`, and the kill-test verdict.
14. Running the same question twice produces identical final numbers (same final spec hash, same seed); the second run's v0 may differ because it starts from the edges the first run wrote back (P22).
15. Stopping and restarting the server keeps past runs available in the sidebar.
16. `data/reports/kill_test.md` exists with a verdict and the tables of section 7.4.
17. With credentials added later (`ANTHROPIC_API_KEY` in `.env`), health reports `live`, a question completes within the cost cap, `run.done.cost_usd` is positive, and the findings carry real source links. This item is checked when the user provides credentials and does not block Phase 1 sign-off.
18. `grep`-level checks: no secret, no personal detail, no comment or docstring, no committed price data anywhere in the repository.
