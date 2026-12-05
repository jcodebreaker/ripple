# Kill test (version 2)

Holdout verdict, scored once on 76 hub-move days with everything frozen: B2 against B1 (primary): **MARGINAL** (mean Spearman gain 0.014, bootstrap probability 0.62, NDCG@10 0.403 against 0.434, placebo p 0.002); M against B1 (secondary): **FAIL** (mean Spearman gain 0.006, bootstrap probability 0.62, NDCG@10 0.420 against 0.434, placebo p 0.068). Mean Spearman: B2 0.068, M 0.061; NDCG@10: B2 0.403, M 0.420. A placebo p above 0.05 means the same links attached to random companies did as well, which is a FAIL whatever the sign.

## Holdout (verdict)

Days scored: 76 of 76 candidates; dropped for fewer than 25 names: 0; Asian name-days whose next local session came more than 5 days later: 5.

| Model | Mean Spearman | Mean NDCG@10 | Direction hits (top 10) |
|---|---|---|---|
| B1 sector beta | 0.054 | 0.434 | 57% |
| B2 direct revenue share | 0.068 | 0.403 | 34% |
| M Ripple propagation | 0.061 | 0.420 | 56% |
| B1* realised sector move (yardstick) | 0.242 | 0.460 | 78% |
| M, rivals of the hub only | | | 62% |

| Comparison | Verdict | Gain | P(better) | 95% interval | NDCG model | NDCG B1 | Placebo mean | Placebo p95 | p placebo |
|---|---|---|---|---|---|---|---|---|---|
| B2 against B1 (primary) | MARGINAL | 0.014 | 0.62 | -0.068 to 0.095 | 0.403 | 0.434 | -0.042 | -0.010 | 0.002 |
| M against B1 (secondary) | FAIL | 0.006 | 0.62 | -0.032 to 0.046 | 0.420 | 0.434 | -0.012 | 0.008 | 0.068 |

| Variant (no verdict) | Days | Spearman B1 | Spearman B2 | Spearman M | Gain M | P(M better) | NDCG M |
|---|---|---|---|---|---|---|---|
| M with first hop only | 76 | 0.054 | 0.068 | 0.062 | 0.008 | 0.66 | 0.421 |
| M with supplier links only | 76 | 0.054 | 0.068 | 0.073 | 0.019 | 0.85 | 0.413 |
| M with customer links only | 76 | 0.054 | 0.068 | 0.035 | -0.019 | 0.00 | 0.437 |
| M with rival links only | 76 | 0.054 | 0.068 | 0.054 | 0.000 | 0.00 | 0.434 |
| M without the theme term | 76 | 0.054 | 0.068 | 0.043 | -0.011 | 0.40 | 0.367 |
| Other hubs removed from the scored set on every day | 76 | 0.052 | 0.062 | 0.049 | -0.003 | 0.45 | 0.432 |
| Asian names excluded | 76 | 0.061 | 0.095 | 0.081 | 0.019 | 0.81 | 0.514 |
| Exposure exponent alpha = 1.0 | 76 | 0.054 | 0.068 | 0.059 | 0.005 | 0.61 | 0.417 |
| Excluding the hub's earnings days | 57 | 0.041 | 0.079 | 0.052 | 0.011 | 0.66 | 0.442 |

| Date | Hub | Score | Names | rho B1 | rho B2 | rho M | rho B1* | NDCG B1 | NDCG B2 | NDCG M |
|---|---|---|---|---|---|---|---|---|---|---|
| 2022-01-13 | tsmc | 3.42 | 40 | 0.04 | 0.24 | -0.01 | -0.12 | 0.54 | 0.38 | 0.39 |
| 2022-01-21 | amzn | 3.75 | 40 | -0.27 | -0.26 | -0.26 | 0.28 | 0.51 | 0.52 | 0.44 |
| 2022-02-24 | tsmc | 3.46 | 40 | -0.42 | 0.08 | -0.42 | 0.43 | 0.31 | 0.33 | 0.32 |
| 2022-04-06 | msft | 3.19 | 40 | 0.19 | 0.20 | 0.31 | -0.06 | 0.20 | 0.48 | 0.40 |
| 2022-04-20 | meta | 4.37 | 40 | 0.13 | 0.15 | 0.03 | 0.12 | 0.61 | 0.55 | 0.60 |
| 2022-04-27 | msft | 4.61 | 38 | 0.39 | -0.13 | 0.08 | 0.41 | 0.26 | 0.26 | 0.20 |
| 2022-04-28 | meta | 4.31 | 38 | 0.25 | 0.12 | 0.25 | 0.19 | 0.25 | 0.36 | 0.29 |
| 2022-05-11 | aapl | 3.75 | 40 | 0.19 | -0.16 | 0.00 | -0.17 | 0.43 | 0.33 | 0.36 |
| 2022-05-24 | googl | 3.62 | 40 | 0.27 | 0.04 | 0.11 | 0.41 | 0.47 | 0.41 | 0.39 |
| 2022-06-21 | meta | 4.07 | 30 | 0.26 | -0.02 | 0.14 | 0.26 | 0.70 | 0.50 | 0.54 |
| 2022-07-05 | googl | 3.39 | 30 | -0.08 | -0.15 | -0.35 | -0.08 | 0.41 | 0.45 | 0.38 |
| 2022-07-12 | msft | 3.58 | 40 | 0.19 | 0.18 | 0.39 | 0.20 | 0.55 | 0.49 | 0.53 |
| 2022-07-22 | googl | 3.61 | 40 | 0.29 | 0.15 | 0.26 | 0.29 | 0.41 | 0.34 | 0.30 |
| 2022-07-27 | msft | 3.38 | 38 | -0.01 | 0.17 | 0.05 | 0.07 | 0.22 | 0.35 | 0.30 |
| 2022-07-29 | amzn | 4.51 | 39 | -0.08 | -0.14 | -0.08 | 0.09 | 0.25 | 0.46 | 0.45 |
| 2022-08-08 | nvda | 3.10 | 40 | 0.44 | 0.10 | 0.42 | 0.47 | 0.42 | 0.43 | 0.42 |
| 2022-09-12 | aapl | 3.14 | 38 | 0.62 | 0.10 | 0.53 | 0.61 | 0.74 | 0.37 | 0.58 |
| 2022-09-20 | aapl | 3.27 | 40 | -0.51 | 0.25 | -0.13 | 0.48 | 0.36 | 0.55 | 0.52 |
| 2022-09-28 | aapl | 3.40 | 40 | -0.38 | 0.48 | 0.16 | 0.23 | 0.52 | 0.75 | 0.65 |
| 2022-10-11 | tsmc | 3.21 | 40 | 0.17 | 0.44 | 0.14 | 0.28 | 0.37 | 0.58 | 0.47 |
| 2022-10-13 | amzn | 4.64 | 39 | 0.14 | 0.04 | -0.08 | 0.12 | 0.38 | 0.45 | 0.45 |
| 2022-11-15 | tsmc | 4.49 | 40 | 0.55 | 0.06 | 0.43 | 0.55 | 0.38 | 0.32 | 0.36 |
| 2022-12-27 | nvda | 3.46 | 30 | 0.35 | -0.29 | 0.12 | 0.35 | 0.71 | 0.30 | 0.45 |
| 2023-01-03 | aapl | 3.33 | 35 | -0.33 | 0.20 | -0.04 | 0.31 | 0.48 | 0.49 | 0.47 |
| 2023-01-12 | tsmc | 3.84 | 40 | 0.36 | -0.05 | 0.32 | 0.23 | 0.33 | 0.26 | 0.28 |
| 2023-02-03 | amzn | 3.83 | 38 | 0.10 | -0.05 | -0.07 | 0.11 | 0.23 | 0.26 | 0.18 |
| 2023-02-08 | googl | 3.46 | 40 | 0.27 | -0.12 | 0.12 | 0.18 | 0.35 | 0.33 | 0.31 |
| 2023-02-15 | tsmc | 3.16 | 40 | 0.23 | 0.16 | 0.19 | 0.31 | 0.48 | 0.40 | 0.34 |
| 2023-04-21 | tsmc | 3.08 | 40 | 0.46 | 0.25 | 0.45 | 0.50 | 0.51 | 0.44 | 0.55 |
| 2023-04-28 | amzn | 3.41 | 41 | -0.01 | 0.10 | 0.26 | -0.06 | 0.10 | 0.31 | 0.21 |
| 2023-05-17 | tsmc | 3.20 | 41 | 0.16 | -0.07 | -0.06 | 0.38 | 0.15 | 0.21 | 0.12 |
| 2023-07-26 | googl | 3.92 | 39 | -0.13 | -0.01 | -0.10 | 0.11 | 0.29 | 0.26 | 0.25 |
| 2023-07-27 | meta | 3.40 | 41 | 0.48 | 0.01 | 0.31 | 0.46 | 0.43 | 0.39 | 0.41 |
| 2023-09-06 | aapl | 3.06 | 41 | -0.07 | 0.34 | 0.24 | -0.09 | 0.29 | 0.54 | 0.47 |
| 2023-11-10 | tsmc | 3.69 | 41 | 0.32 | 0.32 | 0.42 | 0.27 | 0.27 | 0.41 | 0.41 |
| 2023-12-05 | aapl | 3.23 | 41 | 0.22 | 0.15 | 0.30 | 0.28 | 0.48 | 0.29 | 0.36 |
| 2023-12-07 | googl | 3.05 | 41 | 0.06 | 0.46 | 0.22 | 0.06 | 0.43 | 0.61 | 0.62 |
| 2024-01-02 | aapl | 3.98 | 38 | -0.38 | -0.06 | -0.35 | 0.38 | 0.59 | 0.41 | 0.47 |
| 2024-02-05 | nvda | 3.58 | 41 | 0.32 | 0.00 | 0.22 | 0.29 | 0.42 | 0.38 | 0.70 |
| 2024-02-08 | tsmc | 3.45 | 36 | 0.22 | 0.07 | 0.04 | 0.20 | 0.31 | 0.17 | 0.19 |
| 2024-03-14 | msft | 3.46 | 41 | 0.46 | -0.14 | 0.23 | 0.45 | 0.43 | 0.43 | 0.39 |
| 2024-03-21 | aapl | 4.28 | 41 | 0.03 | 0.03 | 0.05 | 0.03 | 0.27 | 0.31 | 0.22 |
| 2024-04-11 | aapl | 3.06 | 41 | -0.37 | 0.16 | -0.10 | 0.36 | 0.44 | 0.36 | 0.29 |
| 2024-04-19 | nvda | 3.90 | 40 | 0.13 | 0.06 | -0.02 | 0.26 | 0.44 | 0.26 | 0.61 |
| 2024-05-03 | aapl | 3.65 | 38 | 0.15 | 0.10 | 0.21 | -0.07 | 0.34 | 0.31 | 0.33 |
| 2024-05-30 | msft | 3.78 | 41 | 0.45 | -0.19 | 0.14 | 0.57 | 0.39 | 0.46 | 0.38 |
| 2024-05-31 | amzn | 3.11 | 41 | 0.51 | 0.00 | 0.32 | 0.54 | 0.53 | 0.34 | 0.36 |
| 2024-07-05 | meta | 3.54 | 31 | -0.39 | 0.02 | -0.40 | 0.39 | 0.54 | 0.52 | 0.52 |
| 2024-07-31 | msft | 3.64 | 40 | 0.31 | -0.08 | 0.20 | 0.26 | 0.40 | 0.50 | 0.50 |
| 2024-08-01 | meta | 4.06 | 39 | -0.17 | 0.18 | 0.04 | 0.13 | 0.41 | 0.33 | 0.30 |
| 2024-09-16 | aapl | 3.17 | 36 | -0.36 | 0.49 | 0.14 | 0.21 | 0.41 | 0.74 | 0.71 |
| 2024-10-22 | msft | 3.22 | 41 | 0.32 | -0.27 | 0.07 | 0.32 | 0.39 | 0.42 | 0.35 |
| 2024-10-30 | googl | 3.12 | 39 | -0.28 | 0.04 | -0.18 | 0.38 | 0.33 | 0.18 | 0.31 |
| 2024-11-21 | googl | 4.65 | 40 | -0.31 | -0.02 | -0.28 | 0.27 | 0.45 | 0.36 | 0.48 |
| 2024-12-10 | googl | 3.99 | 41 | -0.18 | -0.10 | -0.27 | 0.30 | 0.56 | 0.41 | 0.48 |
| 2025-01-16 | aapl | 4.38 | 40 | 0.31 | 0.21 | 0.38 | 0.29 | 0.54 | 0.25 | 0.41 |
| 2025-01-21 | aapl | 3.27 | 31 | -0.17 | 0.03 | -0.11 | 0.17 | 0.46 | 0.47 | 0.51 |
| 2025-05-02 | aapl | 3.29 | 40 | -0.08 | 0.03 | -0.03 | -0.22 | 0.24 | 0.20 | 0.25 |
| 2025-07-15 | nvda | 3.13 | 41 | 0.33 | 0.17 | 0.35 | 0.25 | 0.60 | 0.49 | 0.73 |
| 2025-08-06 | aapl | 4.61 | 41 | 0.27 | -0.22 | 0.13 | 0.27 | 0.60 | 0.31 | 0.50 |
| 2025-08-07 | tsmc | 3.46 | 41 | 0.09 | 0.24 | 0.15 | 0.11 | 0.37 | 0.57 | 0.49 |
| 2025-10-14 | nvda | 3.03 | 41 | 0.24 | 0.20 | 0.28 | 0.24 | 0.53 | 0.37 | 0.52 |
| 2026-01-02 | tsmc | 3.53 | 38 | 0.39 | 0.33 | 0.25 | 0.39 | 0.43 | 0.56 | 0.41 |
| 2026-01-21 | msft | 3.09 | 41 | -0.18 | 0.03 | -0.05 | 0.06 | 0.51 | 0.50 | 0.44 |
| 2026-01-22 | meta | 3.95 | 41 | -0.57 | 0.04 | -0.40 | 0.55 | 0.51 | 0.60 | 0.63 |
| 2026-02-02 | aapl | 3.32 | 41 | -0.16 | 0.08 | -0.11 | 0.03 | 0.59 | 0.32 | 0.39 |
| 2026-03-24 | googl | 3.32 | 41 | -0.24 | -0.07 | -0.15 | 0.20 | 0.53 | 0.52 | 0.56 |
| 2026-04-09 | amzn | 4.21 | 41 | 0.30 | 0.11 | 0.14 | -0.01 | 0.55 | 0.42 | 0.42 |
| 2026-06-01 | nvda | 3.02 | 41 | -0.03 | 0.14 | 0.01 | -0.07 | 0.34 | 0.40 | 0.30 |
| 2026-06-22 | amzn | 3.12 | 36 | -0.69 | -0.18 | -0.49 | 0.55 | 0.66 | 0.40 | 0.45 |
| 2026-07-01 | meta | 4.06 | 41 | -0.72 | 0.10 | -0.58 | 0.69 | 0.62 | 0.31 | 0.38 |
| 2026-07-23 | googl | 3.19 | 41 | -0.42 | -0.14 | -0.40 | 0.35 | 0.60 | 0.40 | 0.45 |
| 2026-08-27 | nvda | 4.08 | 41 | -0.00 | -0.05 | -0.07 | -0.06 | 0.63 | 0.53 | 0.61 |
| 2026-09-09 | meta | 3.22 | 41 | 0.38 | 0.12 | 0.37 | 0.36 | 0.49 | 0.35 | 0.43 |
| 2026-10-19 | amzn | 3.25 | 41 | -0.09 | 0.21 | 0.10 | 0.27 | 0.33 | 0.30 | 0.30 |
| 2026-11-09 | nvda | 4.38 | 41 | -0.15 | 0.10 | 0.08 | 0.20 | 0.35 | 0.28 | 0.34 |

Integrity: Before the holdout was scored, builder A checked every kill-test run, script and test it had executed: all of them computed predictions and metrics only on the 40 development days (version 1 picked the 40 highest scores and found no thin day, so it never observed another candidate) or on synthetic data. The reviewer's scripts that were checked (indep.py, evalx.py, placebo.py, diag2.py, diag3.py) use the same 40 days. The other candidates had only their hub-move selection scores computed.

## Development (exploratory, never a verdict)

Days scored: 40 of 40 candidates; dropped for fewer than 25 names: 0; Asian name-days whose next local session came more than 5 days later: 5.

| Model | Mean Spearman | Mean NDCG@10 | Direction hits (top 10) |
|---|---|---|---|
| B1 sector beta | 0.009 | 0.374 | 52% |
| B2 direct revenue share | 0.064 | 0.399 | 36% |
| M Ripple propagation | 0.014 | 0.371 | 57% |
| B1* realised sector move (yardstick) | 0.157 | 0.435 | 73% |
| M, rivals of the hub only | | | 62% |

| Comparison | Verdict | Gain | P(better) | 95% interval | NDCG model | NDCG B1 | Placebo mean | Placebo p95 | p placebo |
|---|---|---|---|---|---|---|---|---|---|
| B2 against B1 (primary) | PASS | 0.055 | 0.94 | -0.014 to 0.126 | 0.399 | 0.374 | 0.005 | 0.051 | 0.036 |
| M against B1 (secondary) | FAIL | 0.005 | 0.60 | -0.032 to 0.042 | 0.371 | 0.374 | 0.004 | 0.040 | 0.476 |

| Variant (no verdict) | Days | Spearman B1 | Spearman B2 | Spearman M | Gain M | P(M better) | NDCG M |
|---|---|---|---|---|---|---|---|
| M with first hop only | 40 | 0.009 | 0.064 | 0.030 | 0.021 | 0.90 | 0.376 |
| M with supplier links only | 40 | 0.009 | 0.064 | 0.028 | 0.019 | 0.87 | 0.388 |
| M with customer links only | 40 | 0.009 | 0.064 | -0.009 | -0.018 | 0.07 | 0.371 |
| M with rival links only | 40 | 0.009 | 0.064 | 0.011 | 0.002 | 0.64 | 0.372 |
| M without the theme term | 40 | 0.009 | 0.064 | -0.007 | -0.016 | 0.35 | 0.327 |
| Other hubs removed from the scored set on every day | 40 | -0.048 | 0.057 | -0.030 | 0.018 | 0.80 | 0.396 |
| Asian names excluded | 40 | 0.042 | 0.100 | 0.079 | 0.037 | 0.95 | 0.504 |
| Exposure exponent alpha = 1.0 | 40 | 0.009 | 0.064 | 0.011 | 0.002 | 0.56 | 0.380 |
| Excluding the hub's earnings days | 10 | 0.081 | 0.074 | 0.076 | n/a | n/a | 0.402 |

| Date | Hub | Score | Names | rho B1 | rho B2 | rho M | rho B1* | NDCG B1 | NDCG B2 | NDCG M |
|---|---|---|---|---|---|---|---|---|---|---|
| 2022-01-03 | tsmc | 4.82 | 35 | 0.13 | -0.27 | 0.13 | 0.14 | 0.30 | 0.25 | 0.28 |
| 2022-02-02 | googl | 6.80 | 32 | 0.05 | 0.10 | -0.04 | 0.11 | 0.32 | 0.37 | 0.33 |
| 2022-02-04 | amzn | 6.43 | 35 | 0.08 | 0.07 | 0.06 | -0.10 | 0.49 | 0.56 | 0.46 |
| 2022-07-01 | tsmc | 5.93 | 40 | 0.74 | 0.42 | 0.57 | 0.74 | 0.79 | 0.69 | 0.73 |
| 2022-09-01 | nvda | 4.90 | 40 | 0.37 | 0.21 | 0.20 | 0.36 | 0.58 | 0.57 | 0.47 |
| 2022-10-26 | msft | 9.33 | 38 | -0.03 | 0.33 | 0.18 | -0.13 | 0.37 | 0.35 | 0.38 |
| 2022-10-27 | meta | 10.99 | 38 | 0.07 | -0.07 | 0.06 | -0.06 | 0.24 | 0.38 | 0.34 |
| 2022-10-28 | amzn | 6.33 | 39 | -0.01 | -0.04 | -0.11 | -0.05 | 0.12 | 0.34 | 0.27 |
| 2023-01-04 | msft | 7.00 | 40 | 0.33 | 0.08 | 0.11 | 0.32 | 0.21 | 0.47 | 0.42 |
| 2023-02-02 | meta | 9.08 | 37 | -0.01 | 0.03 | -0.12 | 0.09 | 0.39 | 0.26 | 0.21 |
| 2023-02-23 | nvda | 4.73 | 37 | 0.32 | 0.14 | 0.29 | 0.32 | 0.30 | 0.30 | 0.35 |
| 2023-04-26 | msft | 6.57 | 39 | 0.08 | 0.28 | 0.25 | -0.04 | 0.24 | 0.39 | 0.30 |
| 2023-05-25 | nvda | 12.11 | 41 | 0.23 | 0.07 | 0.17 | 0.21 | 0.50 | 0.54 | 0.52 |
| 2023-08-04 | aapl | 7.44 | 40 | 0.11 | -0.14 | -0.04 | 0.07 | 0.32 | 0.35 | 0.29 |
| 2023-10-19 | tsmc | 4.93 | 41 | -0.18 | -0.03 | 0.03 | -0.02 | 0.57 | 0.47 | 0.48 |
| 2023-10-25 | googl | 9.47 | 39 | -0.10 | 0.08 | -0.11 | -0.12 | 0.32 | 0.49 | 0.46 |
| 2023-10-27 | amzn | 5.31 | 41 | -0.08 | 0.07 | -0.17 | 0.09 | 0.29 | 0.44 | 0.44 |
| 2024-01-18 | tsmc | 7.91 | 41 | 0.07 | 0.28 | -0.01 | 0.07 | 0.29 | 0.41 | 0.20 |
| 2024-02-02 | meta | 16.62 | 39 | -0.06 | 0.17 | 0.01 | -0.10 | 0.37 | 0.40 | 0.40 |
| 2024-04-25 | meta | 6.58 | 39 | -0.49 | -0.04 | -0.50 | 0.35 | 0.72 | 0.51 | 0.71 |
| 2024-04-26 | googl | 7.07 | 40 | -0.02 | 0.08 | -0.07 | 0.37 | 0.34 | 0.29 | 0.26 |
| 2024-05-23 | nvda | 4.92 | 41 | -0.03 | 0.22 | -0.02 | 0.10 | 0.22 | 0.49 | 0.36 |
| 2024-06-11 | aapl | 5.79 | 41 | 0.25 | 0.07 | 0.26 | 0.29 | 0.37 | 0.28 | 0.33 |
| 2024-10-17 | tsmc | 5.17 | 41 | -0.03 | 0.02 | 0.07 | 0.08 | 0.58 | 0.59 | 0.44 |
| 2024-11-01 | amzn | 5.29 | 40 | -0.23 | 0.18 | 0.02 | 0.16 | 0.33 | 0.38 | 0.31 |
| 2025-01-22 | msft | 4.96 | 41 | -0.16 | 0.24 | 0.05 | 0.19 | 0.21 | 0.32 | 0.29 |
| 2025-01-27 | nvda | 7.07 | 34 | 0.24 | 0.25 | 0.40 | 0.28 | 0.31 | 0.45 | 0.35 |
| 2025-01-30 | msft | 6.82 | 32 | 0.13 | 0.03 | 0.18 | 0.07 | 0.35 | 0.43 | 0.41 |
| 2025-02-05 | googl | 5.73 | 41 | -0.06 | -0.27 | -0.18 | 0.11 | 0.29 | 0.42 | 0.41 |
| 2025-05-01 | msft | 5.74 | 31 | 0.03 | 0.03 | 0.12 | 0.04 | 0.26 | 0.47 | 0.39 |
| 2025-05-07 | googl | 6.71 | 41 | -0.15 | -0.03 | -0.13 | 0.34 | 0.38 | 0.43 | 0.39 |
| 2025-07-31 | meta | 10.20 | 33 | -0.16 | 0.25 | -0.02 | 0.12 | 0.30 | 0.26 | 0.25 |
| 2025-09-03 | googl | 7.58 | 41 | -0.31 | -0.08 | -0.34 | 0.35 | 0.52 | 0.44 | 0.44 |
| 2025-10-30 | meta | 10.10 | 37 | 0.05 | 0.10 | 0.16 | 0.38 | 0.21 | 0.30 | 0.19 |
| 2025-10-31 | amzn | 7.26 | 40 | 0.17 | 0.11 | 0.15 | 0.05 | 0.48 | 0.35 | 0.33 |
| 2026-01-29 | msft | 7.23 | 39 | 0.14 | -0.11 | 0.03 | -0.00 | 0.44 | 0.18 | 0.30 |
| 2026-04-30 | googl | 7.45 | 37 | 0.00 | 0.16 | -0.04 | 0.14 | 0.37 | 0.42 | 0.41 |
| 2026-06-25 | aapl | 4.95 | 41 | -0.64 | -0.16 | -0.49 | 0.65 | 0.65 | 0.38 | 0.34 |
| 2026-07-31 | amzn | 8.56 | 40 | -0.45 | -0.38 | -0.56 | 0.62 | 0.28 | 0.25 | 0.26 |
| 2026-10-29 | googl | 10.44 | 39 | -0.03 | 0.06 | 0.01 | -0.27 | 0.31 | 0.34 | 0.34 |

## Forward (running; version 2.1, never re-scored)

Days scored: 0 of 0 candidates; dropped for fewer than 25 names: 0; Asian name-days whose next local session came more than 5 days later: 0.

| Model | Mean Spearman | Mean NDCG@10 | Direction hits (top 10) |
|---|---|---|---|
| B1 sector beta | n/a | n/a | n/a |
| B2 direct revenue share | n/a | n/a | n/a |
| M Ripple propagation | n/a | n/a | n/a |
| B1* realised sector move (yardstick) | n/a | n/a | n/a |
| M, rivals of the hub only | | | n/a |

| Comparison | Verdict | Gain | P(better) | 95% interval | NDCG model | NDCG B1 | Placebo mean | Placebo p95 | p placebo |
|---|---|---|---|---|---|---|---|---|---|
| B2 against B1 (primary) | INCONCLUSIVE | n/a | n/a | n/a to n/a | n/a | n/a | n/a | n/a | n/a |
| M against B1 (secondary) | INCONCLUSIVE | n/a | n/a | n/a to n/a | n/a | n/a | n/a | n/a | n/a |

| Variant (no verdict) | Days | Spearman B1 | Spearman B2 | Spearman M | Gain M | P(M better) | NDCG M |
|---|---|---|---|---|---|---|---|

| Date | Hub | Score | Names | rho B1 | rho B2 | rho M | rho B1* | NDCG B1 | NDCG B2 | NDCG M |
|---|---|---|---|---|---|---|---|---|---|---|

Numbers before a checkpoint are running figures, not a verdict. On the forward set PASS and MARGINAL also need p matched at most 0.05.

| Comparison | Verdict | p placebo | p matched | Matched mean gain | Matched p95 gain | Placebo mean Spearman | Matched mean Spearman |
|---|---|---|---|---|---|---|---|
| B2 against B1 (primary) | INCONCLUSIVE | n/a | n/a | n/a | n/a | n/a | n/a |
| M against B1 (secondary) | INCONCLUSIVE | n/a | n/a | n/a | n/a | n/a | n/a |

Range test for direct suppliers: **INCONCLUSIVE** on 0 name-days (at least 100 needed); 80% coverage n/a (needs 0.70 to 0.90); mean interval score n/a against n/a for the sector-only range, better in n/a of 10,000 day resamples (needs 0.90).

Parameters refitted once on 116 past days and frozen through forward day 40: kappa_customer 0.378, kappa_rival 0.064, kappa_supplier 0.364; phi pooled 0.035. Range percentiles from 741 past supplier name-days: {'model': [-1.525612247799069, 1.407390060771705], 'baseline': [-1.5924926081456106, 1.5110087553419533]}.

Matched-placebo bands by beta_theme as of 2026-12-04; cut points 0.5093, 1.0520.
- Band 1: anet, avgo, crus, dell, delta, honhai, orcl, qcom, quanta, swks, wistron, wiwynn
- Band 2: advantest, ase, asml, cls, hpe, ibiden, mpwr, samsung, skhynix, smci, tel, vrt
- Band 3: amat, amd, amkr, cohr, crdo, intc, klac, lite, lrcx, mrvl, mu

Candidate days not scored yet: 0.

## Fitted parameters (development set, written to model_param)

| Parameter | Mean | Day-clustered SE | Observations |
|---|---|---|---|
| kappa_supplier | 0.442 | 0.167 | 248 |
| kappa_customer | 0.517 | 0.176 | 73 |
| kappa_rival | -0.015 | 0.481 | 65 |
| phi_theme:aapl | -0.070 | 0.067 | 3 |
| phi_theme:amzn | 0.008 | 0.033 | 6 |
| phi_theme:googl | 0.026 | 0.035 | 8 |
| phi_theme:meta | 0.007 | 0.032 | 6 |
| phi_theme:msft | -0.017 | 0.037 | 7 |
| phi_theme:nvda | 0.146 | 0.031 | 5 |
| phi_theme:tsmc | 0.146 | 0.067 | 5 |
| phi_theme_pooled | 0.045 | 0.028 | 40 |

## Version 1

Kept unchanged in kill_test_v1.md: MARGINAL, counted as not passed.

## Limitations

- The latest edge versions are applied to past dates, so today's graph is used to explain older moves.
- Prices come from yfinance, an unofficial source; they are prototype data.
- Holdout shocks are smaller than development shocks (scores 3.0 to about 4.7), so a real effect may look weaker there.
- Earnings days of companies that are not hubs are not excluded; their dates are not in the seed.
- SOXX holds the hubs, so phi for nvda and tsmc is partly mechanical. It cannot change B1's ranking within a day, but it overstates the size of the theme channel.
