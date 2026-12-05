type Json = dict[str, object]

MODEL_LABELS = {
    "B1": "B1 sector beta",
    "B2": "B2 direct revenue share",
    "M": "M Ripple propagation",
    "B1*": "B1* realised sector move (yardstick)",
}
COMPARISON_LABELS = {"B2": "B2 against B1 (primary)", "M": "M against B1 (secondary)"}


def as_dict(body: object) -> Json:
    return body if isinstance(body, dict) else {}


def as_list(body: object) -> list[object]:
    return list(body) if isinstance(body, list) else []


def fmt(value: object, digits: int = 3) -> str:
    return f"{value:.{digits}f}" if isinstance(value, float | int) else "n/a"


def _pct(value: object) -> str:
    return f"{100 * value:.0f}%" if isinstance(value, float | int) else "n/a"


def _result(block: Json) -> Json:
    return as_dict(block.get("result"))


def _comparison(block: Json, model: str) -> Json:
    return as_dict(as_dict(block.get("comparisons")).get(model))


def _sentence(block: Json, model: str) -> str:
    c = _comparison(block, model)
    return (
        f"{COMPARISON_LABELS[model]}: **{c.get('verdict', 'n/a')}** (mean Spearman gain "
        f"{fmt(c.get('spearman_gain_over_b1'))}, bootstrap probability "
        f"{fmt(c.get('bootstrap_p_better'), 2)}, "
        f"NDCG@10 {fmt(c.get('ndcg10'))} against {fmt(c.get('ndcg10_b1'))}, placebo p "
        f"{fmt(c.get('p_placebo'))})"
    )


def _b2_versus_m(block: Json) -> str:
    rho = as_dict(_result(block).get("mean_spearman"))
    nd = as_dict(_result(block).get("mean_ndcg10"))
    values = [rho.get("B2"), rho.get("M"), nd.get("B2"), nd.get("M")]
    if not all(isinstance(v, float | int) for v in values):
        return ""
    b2_rho, m_rho, b2_nd, m_nd = (float(v) for v in values if isinstance(v, float | int))
    if b2_rho > m_rho and b2_nd > m_nd:
        return (
            " The plain revenue-share model beat the full propagation model on both rank "
            f"correlation ({fmt(b2_rho)} against {fmt(m_rho)}) and NDCG@10 ({fmt(b2_nd)} against "
            f"{fmt(m_nd)})."
        )
    return (
        f" Mean Spearman: B2 {fmt(b2_rho)}, M {fmt(m_rho)}; "
        f"NDCG@10: B2 {fmt(b2_nd)}, M {fmt(m_nd)}."
    )


def verdict_paragraph(body: Json) -> str:
    holdout = as_dict(body.get("holdout"))
    if not holdout:
        development = as_dict(body.get("development_exploratory"))
        days = _result(development).get("n_days")
        return (
            "The holdout has not been scored yet, so version 2 has no verdict. On the "
            f"{days} development days, which are exploratory and can never give a verdict, "
            f"{_sentence(development, 'B2')}; {_sentence(development, 'M')}."
            f"{_b2_versus_m(development)}"
        )
    block = as_dict(holdout.get("block"))
    days = _result(block).get("n_days")
    return (
        f"Holdout verdict, scored once on {days} hub-move days with everything frozen: "
        f"{_sentence(block, 'B2')}; {_sentence(block, 'M')}.{_b2_versus_m(block)} A placebo p "
        "above 0.05 means the same links attached to random companies did as well, which is a "
        "FAIL whatever the sign."
    )


def _summary_table(block: Json) -> list[str]:
    result = _result(block)
    rho, nd = as_dict(result.get("mean_spearman")), as_dict(result.get("mean_ndcg10"))
    hits = as_dict(result.get("direction_hit_rate_top10"))
    lines = [
        "| Model | Mean Spearman | Mean NDCG@10 | Direction hits (top 10) |",
        "|---|---|---|---|",
    ]
    for model, label in MODEL_LABELS.items():
        lines.append(
            f"| {label} | {fmt(rho.get(model))} | {fmt(nd.get(model))} | {_pct(hits.get(model))} |"
        )
    lines.append(f"| M, rivals of the hub only | | | {_pct(hits.get('M_rivals'))} |")
    return lines


def _comparison_table(block: Json) -> list[str]:
    lines = [
        "| Comparison | Verdict | Gain | P(better) | 95% interval | NDCG model | NDCG B1 "
        "| Placebo mean | Placebo p95 | p placebo |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for model, label in COMPARISON_LABELS.items():
        c = _comparison(block, model)
        low, high = [*as_list(c.get("bootstrap_gain_interval_95")), None, None][:2]
        lines.append(
            f"| {label} | {c.get('verdict', 'n/a')} | {fmt(c.get('spearman_gain_over_b1'))} | "
            f"{fmt(c.get('bootstrap_p_better'), 2)} | {fmt(low)} to {fmt(high)} | "
            f"{fmt(c.get('ndcg10'))} | {fmt(c.get('ndcg10_b1'))} | "
            f"{fmt(c.get('placebo_mean_gain'))} | "
            f"{fmt(c.get('placebo_p95_gain'))} | {fmt(c.get('p_placebo'))} |"
        )
    return lines


def _variant_table(block: Json) -> list[str]:
    lines = [
        "| Variant (no verdict) | Days | Spearman B1 | Spearman B2 | Spearman M | Gain M | "
        "P(M better) | NDCG M |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for body in as_dict(block.get("variants")).values():
        v = as_dict(body)
        rho, nd = as_dict(v.get("mean_spearman")), as_dict(v.get("mean_ndcg10"))
        m = as_dict(as_dict(v.get("comparisons")).get("M"))
        lines.append(
            f"| {v.get('label')} | {v.get('n_days')} | {fmt(rho.get('B1'))} | "
            f"{fmt(rho.get('B2'))} | "
            f"{fmt(rho.get('M'))} | {fmt(m.get('spearman_gain_over_b1'))} | "
            f"{fmt(m.get('bootstrap_p_better'), 2)} | {fmt(nd.get('M'))} |"
        )
    return lines


def _day_table(block: Json) -> list[str]:
    lines = [
        "| Date | Hub | Score | Names | rho B1 | rho B2 | rho M | rho B1* | NDCG B1 | NDCG B2 "
        "| NDCG M |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for row in as_list(_result(block).get("days")):
        d = as_dict(row)
        rho, nd = as_dict(d.get("spearman")), as_dict(d.get("ndcg10"))
        lines.append(
            f"| {d.get('date')} | {d.get('hub')} | {fmt(d.get('score'), 2)} | {d.get('n_names')} | "
            + " | ".join(fmt(rho.get(m), 2) for m in ("B1", "B2", "M", "B1*"))
            + " | "
            + " | ".join(fmt(nd.get(m), 2) for m in ("B1", "B2", "M"))
            + " |"
        )
    return lines


def block_section(title: str, block: Json) -> list[str]:
    if not block:
        return [f"## {title}", "", "Not scored yet.", ""]
    sample = (
        f"Days scored: {_result(block).get('n_days')} of {block.get('candidate_days')} "
        f"candidates; dropped for fewer than 25 names: "
        f"{block.get('days_dropped_for_fewer_than_25_names')}; Asian name-days whose next local "
        f"session came more than 5 days later: "
        f"{block.get('asian_name_days_with_next_session_over_5_days_later')}."
    )
    return [
        f"## {title}",
        "",
        sample,
        "",
        *_summary_table(block),
        "",
        *_comparison_table(block),
        "",
        *_variant_table(block),
        "",
        *_day_table(block),
        "",
    ]


def param_table(body: Json) -> list[str]:
    lines = ["| Parameter | Mean | Day-clustered SE | Observations |", "|---|---|---|---|"]
    for item in as_list(body.get("fitted_parameters")):
        p = as_dict(item)
        params = as_dict(as_dict(p.get("dist")).get("params"))
        lines.append(
            f"| {p.get('name')} | {fmt(params.get('mu'))} | {fmt(params.get('sigma'))} | "
            f"{p.get('n_obs')} |"
        )
    return lines
