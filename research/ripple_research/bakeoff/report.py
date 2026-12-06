from pathlib import Path

from ripple_research.bakeoff.harness import BakeoffReport, ProviderResult

COLUMNS = (
    "Provider",
    "Searches (failed)",
    "Hits",
    "Admitted",
    "Admitted rate",
    "Off host",
    "Late",
    "Admitted undated",
    "Questions with a hit",
    "Cost",
    "Cost per admitted hit",
    "Median latency",
    "Max latency",
)


def row(result: ProviderResult) -> list[str]:
    per_hit = result.cost_per_admitted_hit_usd
    return [
        result.provider,
        f"{result.searched} ({result.failed})",
        str(result.hits),
        str(result.admitted),
        f"{result.admitted_hit_rate:.0%}",
        str(result.dropped_off_host),
        str(result.dropped_late),
        str(result.admitted_undated),
        f"{result.questions_with_admitted_hit} of {result.questions}",
        f"${result.cost_usd:.4f}",
        "-" if per_hit is None else f"${per_hit:.4f}",
        f"{result.median_latency_s:.2f} s",
        f"{result.max_latency_s:.2f} s",
    ]


def markdown(report: BakeoffReport) -> str:
    lines = [
        f"# Search bake-off, as of {report.as_of}",
        "",
        f"{report.questions} questions, one search each, search stage only.",
        "",
        "| " + " | ".join(COLUMNS) + " |",
        "|" + "---|" * len(COLUMNS),
    ]
    lines.extend("| " + " | ".join(row(r)) + " |" for r in report.providers)
    stops = [f"- {r.provider} stopped early: {r.stopped}" for r in report.providers if r.stopped]
    return "\n".join([*lines, *(["", *stops] if stops else [])]) + "\n"


def write_report(report: BakeoffReport, directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "report.json").write_text(report.model_dump_json(indent=2) + "\n", "utf-8")
    (directory / "report.md").write_text(markdown(report), "utf-8")
    return directory
