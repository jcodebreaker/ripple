from collections.abc import Callable
from pathlib import Path

from ripple_data.build import SEED_DIR
from ripple_data.kb.sqlite_kb import SqliteKB
from ripple_data.seeding.files import SeedFiles
from ripple_data.seeding.verify import verify_seed
from ripple_testing.data_seed import Record, append_seed, copy_seed, edit_seed, load_edges


def _claims(record: Record) -> list[dict[str, object]]:
    claims = record["claims"]
    assert isinstance(claims, list)
    return claims


def _table(record: Record) -> dict[str, object]:
    table = _claims(record)[0]["table"]
    assert isinstance(table, dict)
    return table


def test_committed_seed_lists_pending_claims() -> None:
    report = verify_seed(SeedFiles(SEED_DIR))
    assert report.ok
    assert len(report.pending) == 10
    assert sum("column mapping" in p for p in report.pending) == 4
    assert sum("not named in the quote" in p for p in report.pending) == 9
    assert not any("aapl>amkr" in p for p in report.pending)


def test_unnamed_counterparty_needs_an_inferred_edge(tmp_path: Path) -> None:
    files = copy_seed(tmp_path)

    def claim_certainty(record: Record) -> None:
        record["inferred"] = False
        record["prior"] = None
        record["p_exists"] = None

    edit_seed(files, "tsmc>klac:supplier", "FY2026", claim_certainty)
    problems = verify_seed(files).problems
    assert any("tsmc>klac" in p and "must be inferred" in p for p in problems)


def test_name_tie_claim_must_name_the_counterparty(tmp_path: Path) -> None:
    files = copy_seed(tmp_path)

    def unnamed_tie(record: Record) -> None:
        exposure, exists = _claims(record)[:2]
        exists["quote"] = "each comprised 10% or more of our consolidated revenues"
        record["claims"] = [exposure, exists]

    edit_seed(files, "aapl>qcom:supplier", "FY2026", unnamed_tie)
    problems = verify_seed(files).problems
    assert any("aapl>qcom" in p and "naming it" in p for p in problems)
    assert any("aapl>qcom" in p and "name-tie claim" in p for p in problems)


def test_table_claims_follow_their_column_mapping(tmp_path: Path) -> None:
    files = copy_seed(tmp_path)

    def wrong_column(record: Record) -> None:
        _table(record)["columns"] = ["FY2024", "FY2025", "FY2026"]

    def wrong_header(record: Record) -> None:
        _table(record)["header"] = "2030 2029 2028"

    edit_seed(files, "aapl>qcom:supplier", "FY2026", wrong_column)
    edit_seed(files, "googl>lite:supplier", "FY2024", wrong_header)
    problems = verify_seed(files).problems
    assert any("aapl>qcom" in p and "not the FY2026 cell" in p for p in problems)
    assert any("googl>lite" in p and "table header" in p for p in problems)
    assert any("aapl>qcom" in p and "header years" in p for p in problems)


def test_table_header_must_come_before_the_row(tmp_path: Path) -> None:
    files = copy_seed(tmp_path)

    def header_in_cells(record: Record) -> None:
        _table(record)["header"] = "20 20 19"

    edit_seed(files, "aapl>qcom:supplier", "FY2026", header_in_cells)
    problems = verify_seed(files).problems
    assert any("aapl>qcom" in p and "not found before row" in p for p in problems)


def test_recorded_at_needs_a_zone_and_no_future(tmp_path: Path) -> None:
    files = copy_seed(tmp_path)

    def naive(record: Record) -> None:
        record["recorded_at"] = "2026-12-04T00:00:00"

    def future(record: Record) -> None:
        record["recorded_at"] = "2099-01-01T00:00:00Z"

    edit_seed(files, "aapl>amkr:supplier", "FY2025", naive)
    edit_seed(files, "qcom>amkr:supplier", "FY2025", future)
    problems = [p for p in verify_seed(files).problems if "recorded_at" in p]
    assert len(problems) == 2


def test_valid_from_must_be_the_day_after_the_prior_year_end(tmp_path: Path) -> None:
    files = copy_seed(tmp_path)
    assert not [p for p in verify_seed(files).problems if "fiscal year" in p]

    def starting(day: str, minute: int) -> Callable[[Record], None]:
        def change(record: Record) -> None:
            record["valid_from"] = day
            record["recorded_at"] = f"2026-12-05T05:{minute:02d}:00Z"

        return change

    append_seed(files, "aapl>qcom:supplier", "FY2026", starting("2025-09-28", 30))
    append_seed(files, "msft>crdo:supplier", "FY2025", starting("2024-05-01", 30))
    append_seed(files, "nvda>cohr:supplier", "FY2026", starting("2025-07-02", 30))
    problems = sorted(p for p in verify_seed(files).problems if "fiscal year" in p)
    assert problems == [
        "edge aapl>qcom:supplier (FY2026): valid_from 2025-09-28 is a fiscal year-end of "
        "CIK 0000804328; a fiscal year starts the day after",
        "edge msft>crdo:supplier (FY2025): valid_from 2024-05-01 is not the day after the "
        "prior fiscal year-end (2024-04-28)",
        "edge nvda>cohr:supplier (FY2026): valid_from 2025-07-02 is not the day after the "
        "prior fiscal year-end (2025-07-01)",
    ]


def test_corrected_versions_supersede_the_year_end_ones(tmp_path: Path) -> None:
    files = copy_seed(tmp_path)
    kb = SqliteKB(tmp_path / "kb.db", tmp_path / "docs")
    load_edges(files, kb)
    rows = kb.database.execute(
        "SELECT valid_from, superseded_at FROM edge WHERE edge_id = 'aapl>qcom:supplier' "
        "ORDER BY recorded_at"
    ).fetchall()
    assert [(r[0], r[1] is None) for r in rows] == [("2025-09-28", False), ("2025-09-29", True)]
    kb.close()
