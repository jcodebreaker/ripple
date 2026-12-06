# Ripple

Ask a market what-if ("What if Nvidia's CEO left?", "What if a hyperscaler cut chip spending 20%?") and watch the shock spread through the companies linked to it: who is exposed, by how much, and how soon.

Under the hood:

- **Deep research.** AI agents gather evidence from filings, transcripts and news into typed, source-linked facts.
- **Company graph.** A continuously updated map of who supplies and buys from whom.
- **Statistical simulator.** Thousands of runs produce ranges against what the options market already expects.

Language models gather and check evidence and explain the results. Every number shown is computed by code and traceable to a source.

**Status:** early build (Phase 1 demo). Not investment advice.

## Set up

You need [uv](https://docs.astral.sh/uv/) (it installs Python 3.12 if it is missing), Node 22 or later, and `make`.

```sh
make setup
```

This installs the exact versions pinned in `uv.lock` (and, once the web app exists, those in `app/package-lock.json`).

The repository is one uv workspace. Each package (`contracts`, `data`, `engine`, `research`, `app`) has its own `pyproject.toml` that declares what it depends on. A sixth, `testing`, holds the fakes, test helpers and golden harness; it is a development tool that nothing at runtime may import, and `make setup` installs it with the other development tools.

Optional: copy `.env.example` to `.env` to change a setting. Every setting has a safe default, so the file is not required.

## Check

```sh
make check
```

Runs formatting and lint checks, the import rules between packages, the no-comments check, strict type checking and every test suite, without coverage. Size and complexity limits print warnings and never fail. The import rules, checked by `lint-imports`, are: the app may use every package; data, engine and research use only contracts and never each other; contracts uses nothing else in the repository; and no runtime package uses `testing`. Tests never touch the network. Continuous integration runs the same steps on every push and pull request, with the tests run by `make test-coverage`: every package, the web code included, must keep at least 80% coverage.

```sh
make golden-check
```

Runs only the golden tests, which pin today's outputs so a refactor can prove it changed none of them: the engine's outputs and an offline research run are compared with committed files, and the kill test's per-day predictions and development report with committed SHA-256 digests. The kill-test part reads a frozen copy of the knowledge base, `var/goldens/ripple.db`, so using the app does not move it; it is skipped when that copy is absent, as it is in CI. `make golden-update` refreshes the frozen copy from `var/ripple.db` and records new goldens; use it only in a change whose sole purpose is to move the numbers.

## Run

```sh
make run
```

The first run builds the local knowledge base under `var/` (this needs a network connection once, to fetch prices), then serves the app at <http://127.0.0.1:8787>. `uv run ripple-dev serve` serves the same app on synthetic data instead, with no database and no network.

**Two modes.** With no Anthropic credentials, Ripple runs **offline**: research is replayed from recorded public sources and costs nothing. To run research **live**, put `ANTHROPIC_API_KEY=...` in `.env`; each question is then capped at $5 by default (`RIPPLE_COST_CAP_USD`).

**Data caveats.** Prices come from Yahoo Finance through an unofficial library and are never committed to this repository. Price ranges use a realised-volatility proxy, not options data.

## Docs

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md): system architecture
- [`docs/ui-reference.html`](docs/ui-reference.html): approved UI mockup (illustrative data)
- `docs/BUILD_SPEC.md`, `docs/DECISIONS.md`: build spec and decision log (in progress)
