from ripple_data.killtest.markdown import as_dict, as_list, fmt
from ripple_data.worldreplay.registration import (
    COVERAGE_RANGE,
    NOT_WORSE_MARGIN,
    PRIMARY_READING,
    Arm,
    Reading,
)

type Json = dict[str, object]

TITLES = {
    Reading.STRICTLY_BEFORE: "Main reading: strictly earlier events only",
    Reading.ALL_BUT_ONE: "Contaminated companion: all but one event",
}
COMPANION = (
    "Its channel priors and sensitivities can include the scored event's own prices; "
    "it is reported for comparison and never used for the statements."
)
COLUMNS = (
    ("Spearman h1", "spearman_h1"),
    ("Spearman h5", "spearman_h5"),
    ("Ring 0 sign h5", "direction_ring0_h5"),
    ("Ring 1 sign h5", "direction_ring1_h5"),
    ("Coverage h5", "coverage_h5"),
    ("Interval skill h5", "interval_skill_h5"),
)


def _interval(body: Json) -> str:
    found = as_list(body.get("interval_95"))
    if len(found) != 2:
        return "n/a"
    return f"{fmt(found[0])} to {fmt(found[1])}"


def _verdicts(body: Json) -> list[str]:
    worse = as_dict(body.get("not_worse"))
    cover = as_dict(body.get("coverage"))
    low, high = COVERAGE_RANGE
    return [
        f"W not worse than W2 on rank at h5 (margin {NOT_WORSE_MARGIN}): "
        f"**{worse.get('status')}**; mean gain {fmt(worse.get('mean_gain'))}, probability "
        f"{fmt(worse.get('p_not_worse'))}, 95% interval {_interval(worse)}, over "
        f"{worse.get('events', 0)} events.",
        "",
        f"W's 80% range at h5 (target {low:.0%} to {high:.0%}): **{cover.get('status')}**; mean "
        f"coverage {fmt(cover.get('mean_coverage'))}, 95% interval {_interval(cover)}, over "
        f"{cover.get('events', 0)} events.",
        "",
    ]


def _table(body: Json) -> list[str]:
    found = as_dict(body.get("means"))
    lines = [
        "| Arm | " + " | ".join(title for title, _ in COLUMNS) + " |",
        "|---|" + "---|" * len(COLUMNS),
    ]
    for arm in Arm:
        values = as_dict(found.get(arm.value))
        cells = " | ".join(fmt(values.get(key)) for _, key in COLUMNS)
        lines.append(f"| {arm.value} | {cells} |")
    return [*lines, ""]


def _skipped(body: Json) -> list[str]:
    rows = [as_dict(r) for r in as_list(body.get("skipped"))]
    if not rows:
        return []
    return ["Not scored:", "", *[f"- {r.get('event_id')}: {r.get('reason')}" for r in rows], ""]


def _reading(reading: Reading, body: Json) -> list[str]:
    scored = len(as_list(body.get("events")))
    primary = reading is PRIMARY_READING
    return [
        f"## {TITLES[reading]}",
        "",
        f"{scored} events scored, {len(as_list(body.get('skipped')))} not scored.",
        "",
        *(_verdicts(body) if primary else [COMPANION, ""]),
        *_table(body),
        *_skipped(body),
    ]


def render_markdown(report: Json) -> str:
    readings = as_dict(report.get("readings"))
    lines = [
        f"# World replay gauge {report.get('registration')}",
        "",
        str(report.get("role")),
        "",
        f"As of {report.get('as_of')}; registration sha256 {report.get('registration_sha256')}, "
        f"registered at {report.get('registered_at')}; library {report.get('library_version')}; "
        f"engine {report.get('engine_version')}, {report.get('n_runs')} runs per Ripple arm.",
        "",
        str(report.get("honesty")),
        "",
    ]
    for reading in Reading:
        lines += _reading(reading, as_dict(readings.get(reading.value)))
    lines += [f"Known bias: {report.get('known_bias')}", ""]
    return "\n".join(lines)
