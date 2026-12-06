from ripple_data.killtest.markdown import Json, as_dict, fmt

PAST_DAYS = "Past days cannot test this: the model may have read about them."
REGISTRATION = (
    "Arm J scores the model's sealed link readings on forward days. It must beat the sector "
    "rule B1 on days when a company's own filing explained the move, and beat the same "
    "readings attached to the wrong companies and days."
)
ARM_LABELS = {
    "B1": "B1 sector beta",
    "J0": "J0 first-hop links, no reading",
    "J": "J judged links and sector call",
    "Jtheta": "J-theta sector call only (reported, never a verdict)",
    "Jkappa": "J-kappa judged links only (reported, never a verdict)",
}


def _comparison(body: Json, key: str) -> list[str]:
    against_b1 = as_dict(body.get("j_vs_b1"))
    against_j0 = as_dict(body.get("j_vs_j0"))
    scramble = as_dict(against_b1.get("scramble"))
    return [
        f"J against B1 ({key}): **{against_b1.get(key, 'n/a')}** on "
        f"{against_b1.get('days', 0)} informed days; gain {fmt(against_b1.get('spearman_gain'))}, "
        f"bootstrap probability {fmt(against_b1.get('bootstrap_p_better'), 2)}, NDCG@10 "
        f"{fmt(against_b1.get('ndcg10'))} against {fmt(against_b1.get('ndcg10_B1'))}, "
        f"p scrambled {fmt(scramble.get('p_scrambled'))} (labels only "
        f"{fmt(scramble.get('p_label_only'))}, days only {fmt(scramble.get('p_day_only'))}).",
        "",
        f"J against J0 ({key}): **{against_j0.get(key, 'n/a')}**; gain "
        f"{fmt(against_j0.get('spearman_gain'))}, bootstrap probability "
        f"{fmt(against_j0.get('bootstrap_p_better'), 2)}.",
        "",
    ]


def _means(title: str, body: Json) -> list[str]:
    rho, nd = as_dict(body.get("mean_spearman")), as_dict(body.get("mean_ndcg10"))
    lines = [f"{title} ({body.get('days', 0)} days)", "", "| Arm | Spearman | NDCG@10 |"]
    lines.append("|---|---|---|")
    lines += [
        f"| {label} | {fmt(rho.get(a))} | {fmt(nd.get(a))} |" for a, label in ARM_LABELS.items()
    ]
    return [*lines, ""]


def judged_section(body: Json) -> list[str]:
    title = f"## Arm J: model's link readings ({body.get('registration', '7.4 J1')})"
    lines = [title, "", REGISTRATION, "", PAST_DAYS, ""]
    if body.get("status"):
        lines += [f"Status: {body.get('status')}", ""]
    lines += [
        f"Informed days so far: {body.get('informed_days', 0)}; all scored days: "
        f"{body.get('all_days', 0)}. Checkpoints at 20 and 40 informed days; 40 is final.",
        "",
        "Running figures, not a verdict:",
        "",
        *_comparison(as_dict(body.get("comparisons")), "running"),
    ]
    for size, found in as_dict(body.get("checkpoints")).items():
        lines += [f"### Checkpoint at {size} informed days", ""]
        lines += _comparison(as_dict(found), "verdict")
    lines += _means("Informed days", as_dict(body.get("informed")))
    lines += _means("All days, reported only", as_dict(body.get("all_days_row")))
    pilot = as_dict(body.get("pilot"))
    if pilot:
        summary = as_dict(pilot.get("summary"))
        verdict = as_dict(summary.get("j_vs_b1"))
        lines += [
            f"### {pilot.get('heading')}",
            "",
            f"Verdict function: {verdict.get('verdict')}.",
            "",
        ]
        lines += _means("Pilot, informed days", as_dict(summary.get("informed")))
    return lines
