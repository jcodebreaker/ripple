from ripple_data.killtest.markdown import Json, as_dict, fmt

CAVEAT = (
    "Option A tests only that Ripple is not worse than the sector rule and that its links are "
    "sourced; a pass never supports saying that Ripple predicts better."
)


def _option_a(found: Json, key: str) -> str:
    return (
        f"Option A ({key}): **{found.get(key, 'n/a')}** on {found.get('days', 0)} days; "
        f"M minus B1 mean Spearman {fmt(found.get('spearman_gain_over_b1'))}, "
        f"P(not worse by more than 0.05) {fmt(found.get('bootstrap_p_not_worse_by_margin'))} "
        f"(needs 0.90); NDCG@10 M {fmt(found.get('ndcg10'))} against B1 "
        f"{fmt(found.get('ndcg10_b1'))}; quote-backed links {fmt(found.get('quote_backed_share'))} "
        f"of {found.get('links_shown', 0)} link-days (needs 0.95)."
    )


def _sector(found: Json, key: str) -> str:
    return (
        f"Sector-only ranges ({key}): **{found.get(key, 'n/a')}** on "
        f"{found.get('name_days', 0)} supplier name-days (at least 100 needed); 80% coverage "
        f"{fmt(found.get('coverage_80'))} (needs 0.70 to 0.90)."
    )


def _shadow(found: Json, verdict: bool) -> list[str]:
    pinball = as_dict(found.get("range_pinball"))
    means = as_dict(found.get("mean_spearman"))
    lines = [
        f"Shadow arms on {found.get('days', 0)} days, mean Spearman: "
        + (", ".join(f"{k} {fmt(v)}" for k, v in means.items()) or "n/a")
        + f". Range pinball skill {fmt(pinball.get('skill'))} on "
        f"{pinball.get('name_days', 0)} name-days.",
        "",
        *([] if verdict else ["Running figures before a checkpoint, not a verdict.", ""]),
        "| Secondary test | p | Holm p |" + (" Rejected at 0.10 |" if verdict else ""),
        "|---|---|---|" + ("---|" if verdict else ""),
    ]
    for name, body in as_dict(found.get("holm")).items():
        part = as_dict(body)
        row = f"| {name} | {fmt(part.get('p_value'))} | {fmt(part.get('p_holm'))} |"
        lines.append(row + (f" {part.get('rejected')} |" if verdict else ""))
    return lines


def amendment_section(body: Json) -> list[str]:
    title = "## Forward amendment (version 2.2, registered 2026-12-05; v2.1 unchanged)"
    lines = [title, "", CAVEAT, ""]
    if body.get("status"):
        return [*lines, str(body.get("status")), ""]
    lines += [
        f"Option A: {body.get('option_a_status')}. Sector-only range label: "
        f"{body.get('sector_range_label_status')}.",
        "",
        _option_a(as_dict(body.get("option_a")), "running"),
        "",
        _sector(as_dict(body.get("sector_ranges")), "running"),
        "",
        *_shadow(as_dict(body.get("shadow_running")), verdict=False),
        "",
    ]
    for size, found in as_dict(body.get("checkpoints")).items():
        part = as_dict(found)
        lines += [f"### Version 2.2 checkpoint at {size} forward days", ""]
        lines += [_option_a(as_dict(part.get("option_a")), "verdict"), ""]
        lines += [_sector(as_dict(part.get("sector_ranges")), "verdict"), ""]
        lines += [*_shadow(as_dict(part.get("shadow")), verdict=True), ""]
    return lines
