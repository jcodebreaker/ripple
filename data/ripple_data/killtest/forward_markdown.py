from ripple_data.killtest.markdown import (
    COMPARISON_LABELS,
    Json,
    as_dict,
    as_list,
    block_section,
    fmt,
)


def _matched_table(comparisons: Json, key: str = "verdict") -> list[str]:
    lines = [
        f"| Comparison | {key.capitalize()} | p placebo | p matched | Matched mean gain "
        "| Matched p95 gain "
        "| Placebo mean Spearman | Matched mean Spearman |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for model, label in COMPARISON_LABELS.items():
        c = as_dict(comparisons.get(model))
        lines.append(
            f"| {label} | {c.get(key, 'n/a')} | {fmt(c.get('p_placebo'))} | "
            f"{fmt(c.get('p_matched'))} | {fmt(c.get('matched_mean_gain'))} | "
            f"{fmt(c.get('matched_p95_gain'))} | {fmt(c.get('placebo_mean_spearman'))} | "
            f"{fmt(c.get('matched_mean_spearman'))} |"
        )
    return lines


def _range_line(found: Json) -> str:
    return (
        f"Range test for direct suppliers: **{found.get('verdict', 'n/a')}** on "
        f"{found.get('name_days', 0)} name-days (at least 100 needed); 80% coverage "
        f"{fmt(found.get('coverage_80'))} (needs 0.70 to 0.90); mean interval score "
        f"{fmt(found.get('mean_interval_score'))} against "
        f"{fmt(found.get('mean_interval_score_baseline'))} "
        f"for the sector-only range, better in {fmt(found.get('share_of_resamples_better'), 2)} of "
        "10,000 day resamples (needs 0.90)."
    )


def _bands(body: Json) -> list[str]:
    bands = as_dict(body.get("bands"))
    members = as_dict(bands.get("members"))
    cuts = ", ".join(fmt(c, 4) for c in as_list(bands.get("cut_points")))
    lines = [f"Matched-placebo bands by beta_theme as of {bands.get('as_of')}; cut points {cuts}."]
    for band in range(3):
        names = sorted(str(k) for k, v in members.items() if v == band)
        lines.append(f"- Band {band + 1}: {', '.join(names) or 'none'}")
    return lines


def _frozen(body: Json) -> str:
    fit = as_dict(body.get("frozen_fit"))
    kappa = as_dict(fit.get("kappa"))
    parts = ", ".join(f"kappa_{k} {fmt(v)}" for k, v in sorted(kappa.items()))
    return (
        f"Parameters refitted once on {body.get('frozen_past_days')} past days and frozen through "
        f"forward day 40: {parts}; phi pooled {fmt(fit.get('phi_pooled'))}. Range percentiles from "
        f"{body.get('range_past_name_days')} past supplier name-days: "
        f"{as_dict(body.get('range_quantiles'))}."
    )


def _checkpoints(body: Json) -> list[str]:
    lines = []
    for size, found in as_dict(body.get("checkpoints")).items():
        part = as_dict(found)
        lines += [f"### Checkpoint at {size} forward days", ""]
        lines += [*_matched_table(as_dict(part.get("comparisons"))), ""]
        lines += [_range_line(as_dict(part.get("range_test"))), ""]
    return lines


def forward_section(body: Json) -> list[str]:
    title = "Forward (running; version 2.1, never re-scored)"
    if body.get("status"):
        return [f"## {title}", "", str(body.get("status")), ""]
    lines = block_section(title, body)
    lines += [
        "Numbers before a checkpoint are running figures, not a verdict. On the forward set "
        "PASS and MARGINAL also need p matched at most 0.05.",
        "",
        *_matched_table(as_dict(body.get("comparisons")), "running"),
        "",
        _range_line(as_dict(body.get("range_test"))),
        "",
        _frozen(body),
        "",
        *_bands(body),
        "",
        f"Candidate days not scored yet: {body.get('candidates_not_scored_yet')}.",
        "",
    ]
    return lines + _checkpoints(body)
