import json

import httpx2
import pytest

from ripple_contracts.enums import AgentState
from ripple_research.backends.pricing import priced_model
from ripple_research.roles import HAIKU, OPUS, SONNET
from ripple_research.text.windows import WINDOW_CHARS, extraction_windows
from ripple_testing.research import research_kb

type Json = dict[str, object]
FILING_URL = "https://www.sec.gov/Archives/edgar/data/1596532/filing.htm"
ENTITIES = {e.entity_id: e for e in research_kb().list_entities()}


@pytest.mark.parametrize(
    ("served", "requested", "priced"),
    [
        (SONNET, OPUS, SONNET),
        (None, SONNET, SONNET),
        ("claude-opus-9-1", HAIKU, OPUS),
        ("claude-haiku-9-1", HAIKU, HAIKU),
        ("claude-sonnet-9-1", HAIKU, SONNET),
        ("mystery-model", HAIKU, OPUS),
    ],
)
def test_unknown_models_are_priced_at_their_dearest_known_rate(
    served: str | None, requested: str, priced: str
) -> None:
    assert priced_model(served, requested) == priced


class Stub:
    def __init__(self, responses: list[Json]) -> None:
        self.responses = list(responses)
        self.bodies: list[Json] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.bodies.append(json.loads(request.content))
        return httpx2.Response(200, json=self.responses.pop(0))


def message(content: list[Json], stop: str = "end_turn") -> Json:
    usage = {"input_tokens": 100, "output_tokens": 10}
    return {
        "id": "msg_stub",
        "type": "message",
        "role": "assistant",
        "model": SONNET,
        "content": content,
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {**usage, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0},
    }


async def ignore(state: AgentState, detail: str) -> None:
    return None


def test_hints_and_figures_rank_before_plain_mentions() -> None:
    msft, anet = ENTITIES["msft"], ENTITIES["anet"]
    filler = "Arista Networks designs switches. " * 400
    text = (
        "Microsoft agreement. Microsoft risk. "
        + filler
        + "Microsoft is a partner. "
        + filler
        + "Sales to Microsoft represented 19% of total revenue. "
        + filler
    )
    hinted = extraction_windows(text, [msft, anet], {"anet"}, ["Sales to Microsoft represented"])
    assert "19%" in hinted[0]
    plain = extraction_windows(text, [msft, anet], {"anet"})
    assert "19%" in plain[0]
    assert all(len(w) <= WINDOW_CHARS for w in plain)


def test_without_a_known_filer_the_most_named_company_is_presumed_filer() -> None:
    nvda, tsmc = ENTITIES["nvda"], ENTITIES["tsmc"]
    sections = [f"NVIDIA Corporation section {i}. " + "lorem ipsum " * 90 for i in range(40)]
    sections[30] += "We use foundries, such as TSMC, to make our wafers. "
    windows = extraction_windows("".join(sections), [nvda, tsmc], set())
    assert any("TSMC" in w for w in windows)
