import json
from collections.abc import Callable
from datetime import date

import anthropic
import httpx2
import pytest
from pydantic import SecretStr

from ripple_contracts.search import SearchRequest
from ripple_research.errors import SearchFailedError
from ripple_research.roles import SONNET
from ripple_research.search.anthropic_server import AnthropicServerSearch
from ripple_research.search.parallel import ParallelSearch

type Json = dict[str, object]
type Handler = Callable[[httpx2.Request], httpx2.Response]
KEY = "test-parallel-key"
FILING = "https://www.sec.gov/Archives/edgar/data/1/a.htm"
IR = "https://investor.nvidia.com/news/2026/item"
REQUEST = SearchRequest(
    objective="Business link between NVIDIA and TSMC",
    queries=["nvidia tsmc wafer supply agreement " + "word " * 20],
    include_domains=["sec.gov", "investor.nvidia.com"],
    after_date=date(2026, 1, 1),
    published_before=date(2026, 12, 1),
)
PARALLEL_OK: Json = {
    "search_id": "search_1",
    "results": [
        {"url": FILING, "title": "10-K", "publish_date": "2026-02-20", "excerpts": ["TSMC"]},
        {"url": IR, "title": None, "publish_date": None, "excerpts": []},
    ],
    "usage": [{"name": "sku_search", "count": 1}],
    "session_id": "s",
}


def parallel(handler: Handler) -> ParallelSearch:
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    return ParallelSearch(SecretStr(KEY), "basic", http, retry_delay_s=0.0)


async def test_parallel_builds_the_documented_request_and_reads_the_answer() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json=PARALLEL_OK)

    response = await parallel(handler).search(REQUEST)
    sent = seen[0]
    body = json.loads(sent.content)
    assert (sent.method, str(sent.url)) == ("POST", "https://api.parallel.ai/v1/search")
    assert sent.headers["x-api-key"] == KEY
    assert body["mode"] == "basic"
    assert body["objective"] == REQUEST.objective
    assert len(body["search_queries"][0].split()) == 12
    assert body["advanced_settings"] == {
        "max_results": 10,
        "source_policy": {
            "include_domains": ["sec.gov", "investor.nvidia.com"],
            "after_date": "2026-01-01",
        },
    }
    assert set(body) == {
        "objective",
        "search_queries",
        "mode",
        "max_chars_total",
        "advanced_settings",
    }
    assert [h.published_at for h in response.hits] == [date(2026, 2, 20), None]
    assert response.hits[0].excerpts == ["TSMC"]
    assert response.usage.cost_usd == pytest.approx(0.005)
    assert response.provider_ref == "search_1"


@pytest.mark.parametrize(
    ("statuses", "calls", "reason"),
    [
        ([401], 1, "the API key was refused"),
        ([402], 1, "no credit"),
        ([500, 500, 500], 3, "HTTP 500"),
        ([429, 429, 429], 3, "rate limited"),
    ],
)
async def test_parallel_errors_are_typed_and_only_transient_ones_retried(
    statuses: list[int], calls: int, reason: str
) -> None:
    seen: list[int] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(1)
        return httpx2.Response(statuses[len(seen) - 1], headers={"retry-after": "0"}, json={})

    with pytest.raises(SearchFailedError) as raised:
        await parallel(handler).search(REQUEST)
    assert len(seen) == calls
    assert reason in str(raised.value)
    assert KEY not in str(raised.value)


async def test_parallel_recovers_after_a_rate_limit() -> None:
    replies = [httpx2.Response(429, json={}), httpx2.Response(200, json=PARALLEL_OK)]
    response = await parallel(lambda request: replies.pop(0)).search(REQUEST)
    assert len(response.hits) == 2


@pytest.mark.parametrize(
    ("error", "held"),
    [(httpx2.ConnectTimeout, 0.0), (httpx2.ConnectError, 0.0), (httpx2.ReadTimeout, 0.005)],
)
async def test_parallel_transport_failure_holds_the_ceiling_only_once_sent(
    error: type[httpx2.TransportError], held: float
) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise error("failed", request=request)

    with pytest.raises(SearchFailedError) as raised:
        await parallel(handler).search(REQUEST)
    assert raised.value.measured_usd == 0.0
    assert raised.value.held_usd == pytest.approx(held)


def anthropic_reply(content: list[Json]) -> Json:
    return {
        "id": "msg_search",
        "type": "message",
        "role": "assistant",
        "model": SONNET,
        "content": content,
        "stop_reason": "end_turn",
        "stop_sequence": None,
        "usage": {
            "input_tokens": 10_000,
            "output_tokens": 50,
            "server_tool_use": {"web_search_requests": 1},
        },
    }


def anthropic_search(reply: Json, bodies: list[Json]) -> AnthropicServerSearch:
    def handler(request: httpx2.Request) -> httpx2.Response:
        bodies.append(json.loads(request.content))
        return httpx2.Response(200, json=reply)

    client = anthropic.AsyncAnthropic(
        api_key="test-key",
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)),
        max_retries=0,
    )
    return AnthropicServerSearch(client)


async def test_anthropic_server_search_reads_results_and_charges_tokens_and_fee() -> None:
    result: Json = {
        "type": "web_search_tool_result",
        "tool_use_id": "srvtoolu_1",
        "content": [
            {
                "type": "web_search_result",
                "url": FILING,
                "title": "10-K",
                "page_age": "February 20, 2026",
                "encrypted_content": "x",
            }
        ],
    }
    citation: Json = {
        "type": "web_search_result_location",
        "url": FILING,
        "title": "10-K",
        "cited_text": "TSMC manufactures",
        "encrypted_index": "i",
    }
    text: Json = {"type": "text", "text": "done", "citations": [citation]}
    bodies: list[Json] = []
    response = await anthropic_search(anthropic_reply([result, text]), bodies).search(REQUEST)
    tool = bodies[0]["tools"]
    assert isinstance(tool, list)
    assert tool[0]["max_uses"] == 1
    assert tool[0]["allowed_domains"] == ["sec.gov", "investor.nvidia.com"]
    assert bodies[0]["model"] == SONNET
    assert response.hits[0].published_at == date(2026, 2, 20)
    assert response.hits[0].excerpts == ["TSMC manufactures"]
    assert response.usage.cost_usd == pytest.approx((10_000 * 2 + 50 * 10) / 1e6 + 0.01)


async def test_anthropic_server_search_error_block_is_a_typed_failure_with_its_cost() -> None:
    error: Json = {
        "type": "web_search_tool_result",
        "tool_use_id": "srvtoolu_1",
        "content": {"type": "web_search_tool_result_error", "error_code": "too_many_requests"},
    }
    with pytest.raises(SearchFailedError) as raised:
        await anthropic_search(anthropic_reply([error]), []).search(REQUEST)
    assert "too_many_requests" in str(raised.value)
    assert raised.value.measured_usd > 0.0
    assert raised.value.held_usd == 0.0
