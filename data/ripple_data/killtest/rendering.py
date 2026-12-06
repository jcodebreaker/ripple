import json
from pathlib import Path

from ripple_data.killtest.amendment_markdown import amendment_section
from ripple_data.killtest.forward_markdown import forward_section
from ripple_data.killtest.judged_markdown import judged_section
from ripple_data.killtest.markdown import (
    Json,
    as_dict,
    as_list,
    block_section,
    param_table,
    verdict_paragraph,
)


def render_markdown(body: Json) -> str:
    holdout = as_dict(body.get("holdout"))
    lines = ["# Kill test (version 2)", "", verdict_paragraph(body), ""]
    lines += block_section("Holdout (verdict)", as_dict(holdout.get("block")))
    if holdout:
        lines += ["Integrity: " + str(holdout.get("integrity")), ""]
    lines += block_section(
        "Development (exploratory, never a verdict)", as_dict(body.get("development_exploratory"))
    )
    lines += forward_section(as_dict(body.get("forward")))
    amendment = as_dict(body.get("forward_v2_2"))
    if amendment:
        lines += amendment_section(amendment)
    judged = as_dict(body.get("forward_judged"))
    if judged:
        lines += judged_section(judged)
    lines += ["## Fitted parameters (development set, written to model_param)", ""]
    lines += [*param_table(body), ""]
    lines += [
        "## Version 1",
        "",
        "Kept unchanged in kill_test_v1.md: MARGINAL, counted as not passed.",
        "",
    ]
    lines += ["## Limitations", "", *[f"- {item}" for item in as_list(body.get("limitations"))], ""]
    return "\n".join(lines)


def write_reports(body: Json, directory: Path) -> tuple[Path, Path]:
    directory.mkdir(parents=True, exist_ok=True)
    json_path = directory / "kill_test.json"
    md_path = directory / "kill_test.md"
    json_path.write_text(json.dumps(body, indent=2) + "\n", "utf-8")
    md_path.write_text(render_markdown(body), "utf-8")
    return json_path, md_path
