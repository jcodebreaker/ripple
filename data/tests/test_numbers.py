import pytest

from ripple_contracts.enums import SlotKind
from ripple_contracts.hashing import claim_id
from ripple_data.seeding.models import SeedTable
from ripple_data.seeding.numbers import (
    clause_of,
    measure_problem,
    tied_for,
    tied_number,
    value_problem,
    value_span,
)

MULTI_YEAR = (
    "Sales to the other end customer represented 26%, 20%, and 18% of our total revenue "
    "for the years ended December 31, 2025, 2024, and 2023, respectively."
)


def test_clean_revenue_shares_pass_the_measure_rules() -> None:
    assert value_problem(MULTI_YEAR, 0.2) is None
    assert value_problem("Apple accounted for 91 percent of net sales.", 0.91) is None


@pytest.mark.parametrize(
    ("quote", "expected"),
    [
        ("Apple accounted for 30% of our accounts receivable.", "no revenue"),
        ("Apple receivables were 30% of total sales.", "receivable"),
        ("Revenue from Apple grew 30% in 2025.", "grew"),
        ("Apple accounted for more than 30% of revenue.", "more than"),
        ("Apple accounted for 30% or more of revenue.", "or more"),
        ("Apple accounted for at least 30% of revenue.", "at least"),
        ("Apple accounted for 25-30% of revenue.", "25-30%"),
        ("Apple accounted for between 25% and 30% of revenue.", "between"),
    ],
)
def test_measures_that_change_the_meaning_are_refused(quote: str, expected: str) -> None:
    problem = value_problem(quote, 0.3)
    assert problem is not None
    assert expected in problem


def test_missing_values_and_table_cells() -> None:
    quote = "Customer/licensee (x) 22 % 21 % 22 % Customer/licensee (y) 20 19 * 18"
    mapping = SeedTable(
        header="2026 2025 2024 2023",
        row="Customer/licensee (y)",
        columns=["FY2026", "FY2025", "FY2024", "FY2023"],
    )
    assert value_problem(MULTI_YEAR, 0.5) == "value 0.5 not found in its quote"
    cell = tied_for(quote, 0.19, mapping, "FY2025")
    assert cell is not None
    assert quote[cell.start : cell.end] == "19"
    assert measure_problem(quote, cell) == "no revenue or sales word in the number's clause"
    assert tied_for(quote, 0.2, mapping, "FY2025") is None
    assert tied_for(quote, 0.18, mapping, "FY2023") is not None
    assert tied_for(quote, 0.18, mapping, "FY2024") is None
    assert tied_for(quote, 0.2, mapping, "FY2030") is None
    assert tied_for(quote, 0.2, mapping.model_copy(update={"row": "(q)"}), "FY2026") is None
    short = mapping.model_copy(update={"columns": [*mapping.columns, "FY2022"]})
    assert tied_for(quote, 0.18, short, "FY2022") is None
    assert tied_number(quote, 0.2) is None


def test_clauses_stop_at_sentence_and_semicolon_breaks() -> None:
    quote = "Revenue was strong; Apple was 30% of receivables. Sales rose 3.5% overall."
    start = quote.index("30%")
    assert clause_of(quote, start, start + 3) == " Apple was 30% of receivables"


def test_value_spans_point_at_the_tied_number_and_split_claim_ids() -> None:
    document = (
        "Preamble.\n"
        + MULTI_YEAR.replace("represented ", "represented" + chr(0xA0) + " ")
        + " End."
    )
    spans = {v: value_span(document, MULTI_YEAR, v) for v in (0.26, 0.2, 0.18)}
    assert {document[a:b] for a, b in spans.values()} == {"26%", "20%", "18%"}
    slot = f"edge:msft>anet:supplier:{SlotKind.EDGE_EXPOSURE.value}"
    ids = {claim_id("doc_x", (0, 10), slot, MULTI_YEAR, value_span=s) for s in spans.values()}
    assert len(ids) == 3
    with pytest.raises(ValueError, match="cannot be placed"):
        value_span(document, MULTI_YEAR, 0.5)
    with pytest.raises(ValueError, match="cannot be placed"):
        value_span("unrelated text", MULTI_YEAR, 0.2)
