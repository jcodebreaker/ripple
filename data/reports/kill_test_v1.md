# Kill test

On 40 days between 2022-01-03 and 2026-10-29 when one of the seven hubs moved sharply, the graph model did slightly better than sector beta alone, but not by enough to clear every bar: mean rank correlation 0.049 for the graph model against 0.029 for sector beta alone (gain 0.020; the graph model came out ahead in 86% of bootstrap resamples), and NDCG@10 of 0.387 against 0.391. Verdict: **MARGINAL**.

## Result

| Model | Mean Spearman | Mean NDCG@10 | Direction hits (top 10) |
|---|---|---|---|
| B1 sector beta | 0.029 | 0.391 | 52% |
| B2 naive revenue share | 0.080 | 0.410 | 61% |
| M Ripple propagation | 0.049 | 0.387 | 57% |
| M, rivals of the hub only | | | 63% |

Bootstrap 95% interval of the Spearman gain (M minus B1): -0.016 to 0.057.

## Sample

Hub-move score threshold used: 3.0. Candidate days after dropping macro days: 116. Days skipped because fewer than 25 names had data: 0. Current edges: 157.

## Sensitivities

| Variant | Days | Verdict | Spearman M | Spearman B1 | Gain | P(M better) | NDCG M | NDCG B1 |
|---|---|---|---|---|---|---|---|---|
| Exposure exponent alpha = 1.0 | 40 | MARGINAL | 0.048 | 0.029 | 0.019 | 89% | 0.397 | 0.391 |
| First hop only | 40 | MARGINAL | 0.055 | 0.029 | 0.026 | 95% | 0.396 | 0.391 |
| Excluding the hub's earnings days | 10 | INCONCLUSIVE | 0.081 | 0.059 | 0.022 | 75% | 0.437 | 0.461 |
| Asian names excluded | 40 | MARGINAL | 0.071 | 0.041 | 0.030 | 92% | 0.482 | 0.472 |

## Fitted parameters (written to model_param)

| Parameter | Mean | Standard error | Observations |
|---|---|---|---|
| kappa_supplier | 0.426 | 0.096 | 248 |
| kappa_customer | 0.519 | 0.195 | 73 |
| kappa_rival | 0.016 | 0.320 | 73 |
| phi_theme:aapl | -0.070 | 0.165 | 3 |
| phi_theme:amzn | 0.008 | 0.044 | 6 |
| phi_theme:googl | 0.026 | 0.045 | 8 |
| phi_theme:meta | 0.007 | 0.039 | 6 |
| phi_theme:msft | -0.017 | 0.051 | 7 |
| phi_theme:nvda | 0.146 | 0.039 | 5 |
| phi_theme:tsmc | 0.146 | 0.126 | 5 |
| phi_theme_pooled | 0.045 | 0.028 | 40 |

## Days

| Date | Hub | Score | Names | rho B1 | rho B2 | rho M | NDCG B1 | NDCG B2 | NDCG M |
|---|---|---|---|---|---|---|---|---|---|
| 2022-01-03 | tsmc | 4.82 | 35 | 0.18 | -0.23 | 0.17 | 0.32 | 0.32 | 0.29 |
| 2022-02-02 | googl | 6.81 | 33 | 0.05 | 0.11 | -0.02 | 0.33 | 0.45 | 0.35 |
| 2022-02-04 | amzn | 6.44 | 35 | 0.17 | 0.11 | 0.15 | 0.47 | 0.60 | 0.44 |
| 2022-07-01 | tsmc | 5.93 | 40 | 0.80 | 0.43 | 0.66 | 0.80 | 0.73 | 0.77 |
| 2022-09-01 | nvda | 4.90 | 40 | 0.58 | 0.09 | 0.40 | 0.61 | 0.54 | 0.49 |
| 2022-10-26 | msft | 9.33 | 40 | 0.10 | 0.24 | 0.26 | 0.29 | 0.26 | 0.30 |
| 2022-10-27 | meta | 10.99 | 40 | 0.16 | -0.10 | 0.05 | 0.23 | 0.34 | 0.33 |
| 2022-10-28 | amzn | 6.33 | 40 | 0.11 | -0.01 | -0.02 | 0.11 | 0.34 | 0.25 |
| 2023-01-04 | msft | 7.00 | 40 | 0.33 | 0.10 | 0.11 | 0.21 | 0.40 | 0.43 |
| 2023-02-02 | meta | 9.08 | 40 | -0.15 | -0.02 | -0.27 | 0.34 | 0.28 | 0.18 |
| 2023-02-23 | nvda | 4.73 | 37 | 0.31 | 0.13 | 0.31 | 0.30 | 0.28 | 0.36 |
| 2023-04-26 | msft | 6.57 | 41 | -0.04 | 0.31 | 0.17 | 0.24 | 0.44 | 0.28 |
| 2023-05-25 | nvda | 12.11 | 41 | 0.25 | 0.11 | 0.23 | 0.51 | 0.55 | 0.53 |
| 2023-08-04 | aapl | 7.44 | 41 | 0.06 | -0.14 | -0.10 | 0.31 | 0.32 | 0.27 |
| 2023-10-19 | tsmc | 4.94 | 41 | -0.18 | -0.03 | 0.01 | 0.60 | 0.48 | 0.50 |
| 2023-10-25 | googl | 9.47 | 41 | 0.09 | 0.21 | 0.10 | 0.37 | 0.54 | 0.53 |
| 2023-10-27 | amzn | 5.31 | 41 | -0.23 | 0.16 | -0.05 | 0.27 | 0.41 | 0.42 |
| 2024-01-18 | tsmc | 7.91 | 41 | 0.17 | 0.34 | 0.18 | 0.39 | 0.59 | 0.29 |
| 2024-02-02 | meta | 16.62 | 41 | -0.09 | 0.15 | -0.05 | 0.38 | 0.44 | 0.41 |
| 2024-04-25 | meta | 6.58 | 41 | -0.57 | -0.06 | -0.58 | 0.72 | 0.43 | 0.71 |
| 2024-04-26 | googl | 7.07 | 41 | 0.29 | 0.25 | 0.32 | 0.33 | 0.33 | 0.26 |
| 2024-05-23 | nvda | 4.92 | 41 | 0.01 | 0.19 | 0.01 | 0.24 | 0.50 | 0.39 |
| 2024-06-11 | aapl | 5.79 | 41 | 0.14 | 0.13 | 0.23 | 0.37 | 0.29 | 0.33 |
| 2024-10-17 | tsmc | 5.17 | 41 | 0.16 | 0.05 | 0.22 | 0.64 | 0.54 | 0.48 |
| 2024-11-01 | amzn | 5.29 | 41 | -0.13 | 0.28 | 0.13 | 0.39 | 0.42 | 0.35 |
| 2025-01-22 | msft | 4.96 | 41 | -0.25 | 0.24 | -0.03 | 0.29 | 0.33 | 0.38 |
| 2025-01-27 | nvda | 7.07 | 34 | 0.24 | 0.24 | 0.39 | 0.31 | 0.44 | 0.29 |
| 2025-01-30 | msft | 6.82 | 34 | 0.23 | 0.01 | 0.21 | 0.35 | 0.36 | 0.41 |
| 2025-02-05 | googl | 5.73 | 41 | -0.23 | -0.33 | -0.33 | 0.30 | 0.39 | 0.42 |
| 2025-05-01 | msft | 5.74 | 34 | -0.06 | 0.05 | 0.12 | 0.27 | 0.46 | 0.39 |
| 2025-05-07 | googl | 6.71 | 41 | -0.16 | -0.08 | -0.16 | 0.41 | 0.42 | 0.41 |
| 2025-07-31 | meta | 10.20 | 36 | -0.36 | 0.17 | -0.26 | 0.29 | 0.26 | 0.24 |
| 2025-09-03 | googl | 7.58 | 41 | -0.35 | -0.05 | -0.33 | 0.57 | 0.55 | 0.48 |
| 2025-10-30 | meta | 10.10 | 41 | -0.03 | 0.03 | 0.05 | 0.27 | 0.30 | 0.24 |
| 2025-10-31 | amzn | 7.26 | 41 | 0.18 | 0.15 | 0.19 | 0.55 | 0.34 | 0.42 |
| 2026-01-29 | msft | 7.23 | 41 | -0.17 | -0.03 | -0.16 | 0.42 | 0.10 | 0.28 |
| 2026-04-30 | googl | 7.45 | 41 | 0.23 | 0.20 | 0.20 | 0.37 | 0.38 | 0.40 |
| 2026-06-25 | aapl | 4.95 | 41 | -0.48 | -0.09 | -0.34 | 0.72 | 0.48 | 0.39 |
| 2026-07-31 | amzn | 8.56 | 41 | -0.30 | -0.27 | -0.35 | 0.37 | 0.44 | 0.34 |
| 2026-10-29 | googl | 10.44 | 41 | 0.07 | 0.17 | 0.12 | 0.40 | 0.35 | 0.44 |

## Limitations

- The latest edge versions are applied to past dates, so today's graph is used to explain older moves.
- Prices come from yfinance, an unofficial source; they are prototype data.
- About 30 to 40 hub-move days is a small sample; a verdict can flip with a few days.
