import math
from collections.abc import Sequence
from dataclasses import dataclass

from ripple_research.roles import FALLBACK_MODELS, HAIKU, OPUS, SONNET

PER_MILLION = 1_000_000.0
WEB_SEARCH_USD = 0.01
PARALLEL_SEARCH_USD: dict[str, float] = {
    "turbo": 0.001,
    "fast": 0.001,
    "basic": 0.005,
    "advanced": 0.005,
}
PARALLEL_INCLUDED_RESULTS = 10
PARALLEL_EXTRA_RESULT_USD = 0.001
PARALLEL_EXTRACT_URL_USD = 0.001
HAIKU_LONG_PROMPT_TOKENS = 100_000
SEARCH_RESULT_TOKENS = 10_000


@dataclass(frozen=True)
class Price:
    input_usd: float
    output_usd: float
    cache_read_usd: float
    cache_write_usd: float


PRICES: dict[str, Price] = {
    OPUS: Price(4.00, 20.00, 0.20, 5.00),
    SONNET: Price(2.00, 10.00, 0.10, 2.50),
    HAIKU: Price(0.10, 0.50, 0.01, 0.125),
}
HAIKU_LONG = Price(0.50, 2.50, 0.05, 0.625)


@dataclass(frozen=True)
class TokenUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    web_searches: int = 0

    def plus(self, other: "TokenUsage") -> "TokenUsage":
        return TokenUsage(
            self.input_tokens + other.input_tokens,
            self.output_tokens + other.output_tokens,
            self.cache_read_tokens + other.cache_read_tokens,
            self.cache_write_tokens + other.cache_write_tokens,
            self.web_searches + other.web_searches,
        )


CHARS_PER_TOKEN = 2
FAMILIES = ("opus", "sonnet", "haiku")


def _dearest(models: list[str]) -> str:
    return max(models, key=lambda m: (PRICES[m].output_usd, PRICES[m].input_usd, m))


def priced_model(served: str | None, requested: str) -> str:
    if served is None:
        return requested
    if served in PRICES:
        return served
    family = [m for m in PRICES if any(f in served and f in m for f in FAMILIES)]
    return _dearest(family or list(PRICES))


def reachable_models(model: str, fallbacks: str | None) -> list[str]:
    extra = FALLBACK_MODELS if fallbacks else frozenset()
    known = sorted(m for m in {model, *extra} if m in PRICES)
    return known or sorted(PRICES)


def search_contexts(prompt_tokens: int, max_tokens: int, searches: int) -> list[int]:
    grown = [prompt_tokens + max_tokens + i * SEARCH_RESULT_TOKENS for i in range(1, searches + 1)]
    return [prompt_tokens, *grown]


def _reading(model: str, contexts: Sequence[int]) -> float:
    prices = [price_for(model, TokenUsage(input_tokens=c)) for c in contexts]
    return sum(c * p.cache_write_usd for c, p in zip(contexts, prices, strict=True)) / PER_MILLION


def _writing(model: str, contexts: Sequence[int], max_tokens: int) -> float:
    rate = max(price_for(model, TokenUsage(input_tokens=c)).output_usd for c in contexts)
    return max_tokens * rate / PER_MILLION


def call_ceiling_usd(
    prompt_chars: int, max_tokens: int, searches: int, models: Sequence[str]
) -> float:
    prompt_tokens = math.ceil(prompt_chars / CHARS_PER_TOKEN)
    contexts = search_contexts(prompt_tokens, max_tokens, searches)
    reading = sum(_reading(m, contexts) for m in models)
    writing = max(_writing(m, contexts, max_tokens) for m in models)
    return reading + writing + len(models) * searches * WEB_SEARCH_USD


def price_for(model: str, usage: TokenUsage) -> Price:
    prompt = usage.input_tokens + usage.cache_read_tokens + usage.cache_write_tokens
    if model == HAIKU and prompt > HAIKU_LONG_PROMPT_TOKENS:
        return HAIKU_LONG
    return PRICES[model]


def cost_usd(model: str, usage: TokenUsage) -> float:
    price = price_for(model, usage)
    tokens = (
        usage.input_tokens * price.input_usd
        + usage.output_tokens * price.output_usd
        + usage.cache_read_tokens * price.cache_read_usd
        + usage.cache_write_tokens * price.cache_write_usd
    )
    return tokens / PER_MILLION + usage.web_searches * WEB_SEARCH_USD
