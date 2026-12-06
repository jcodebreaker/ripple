# World catalogue

`catalogue.json` lists every market, group and stock a world event can select (`ripple_contracts.world.Catalogue`). Symbols and names only: no prices and nothing computed from prices. `light_names.json` is the explicit list of light names, with ticker, CIK and sector; it is also the exclusion list that keeps light names out of v2.1, v2.2 and every company arm. `verify_seed` refuses a company-graph entity or seed event on that list; HPQ, IBM and TXN are grandfathered because the kill-test seed events already use them.

## Sources

| What | Source | Fetched |
|---|---|---|
| S&P 500 roster (tickers, names, GICS sectors) | https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv (repository data last updated 2026-11-05, 503 rows; licence ODC-PDDL, data taken from Wikipedia; only facts such as tickers, names and sectors are committed) | 2026-12-06 (UTC) |
| CIKs | SEC company ticker file, https://www.sec.gov/files/company_tickers.json, fetched with Ripple's generic User-Agent | 2026-12-06 (UTC) |
| Deep names | `data/seed/entities.csv` (the 42 company-graph names) | |

Regenerate both files with `uv run ripple-data world-catalogue --version NAME` (network). The command refuses the version name already committed: seeds are append-only, so a new roster needs a new catalogue version. The roster is today's list, so names that left the index are missing from past records: a known bias.

## Rings

- Ring 0: S&P 500, Nasdaq 100, NYSE Composite, Russell 2000, VIX.
- Ring 1: the 11 SPDR sector funds, 16 industry funds (airlines, oil producers, oil services, defence, semiconductors, banks, regional banks, insurance, transports, homebuilders, retail, biotech, software, gold miners, metals and mining, agribusiness) and the channel yardsticks (Brent, WTI, natural gas, gold, US ten-year yield, dollar index, dry bulk shipping, wheat, high yield, China, emerging markets, copper; defence and chips are the ITA and SOXX industry funds).
- Ring 2: the 42 deep names plus every other roster company as a light name. A roster row that shares a deep name's CIK (Alphabet's second share class) stays out, because the deep row already covers that company.

## Rules

- Stock ids are `stk_` plus the lower-case Yahoo symbol (`BRK.B` becomes `BRK-B`, id `stk_brk-b`), so ids are unique by construction.
- A light name's sector is its GICS sector's SPDR fund. Deep names outside the S&P 500 (all hardware and chip companies) take the technology fund.
- Light names have no logo file: the web app's existing logo lookup falls back to initials. Deep names keep their company-graph logos (`logo_key` maps the row to its entity id).
