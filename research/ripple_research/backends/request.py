import re
from dataclasses import dataclass
from typing import Literal

import anthropic
from anthropic.types.beta import (
    BetaMessageParam,
    BetaOutputConfigParam,
    BetaTextBlockParam,
    BetaToolChoiceParam,
    BetaToolParam,
    BetaToolUnionParam,
    BetaWebSearchTool20260209Param,
)
from pydantic import BaseModel

from ripple_research.backends.base import CallRequest
from ripple_research.roles import FALLBACK_MODELS, WEB_SEARCH_MAX_USES

FALLBACK_BETA = "server-side-fallback-2026-07-01"
URL = re.compile(r"https?://[^\s\"'<>\\)\]]+")
MAX_SOURCE_URLS = 40
SOURCES_NOTE = "\n\nSources opened or found during the research:\n"
STRUCTURING_NOTE = (
    "Your research notes from the previous step follow. Turn them into the required answer. "
    "Use only what the notes support.\n\n<research_notes>\n{notes}\n</research_notes>"
)


@dataclass(frozen=True)
class CreateArgs:
    model: str
    max_tokens: int
    system: list[BetaTextBlockParam]
    output_config: BetaOutputConfigParam
    tools: list[BetaToolUnionParam]
    tool_choice: BetaToolChoiceParam | None
    betas: list[str]
    fallbacks: Literal["default"] | None


def output_schema(model: type[BaseModel]) -> dict[str, object]:
    return dict(anthropic.transform_schema(model))


def _client_tool(name: str, description: str, model: type[BaseModel]) -> BetaToolParam:
    return {
        "name": name,
        "description": description,
        "input_schema": output_schema(model),
        "strict": True,
    }


def tool_params[T: BaseModel](request: CallRequest[T]) -> list[BetaToolUnionParam]:
    tools: list[BetaToolUnionParam] = []
    if request.tools is not None:
        tools.extend(
            _client_tool(s.name, s.description, s.input_model) for s in request.tools.specs()
        )
    if request.web_search:
        search: BetaWebSearchTool20260209Param = {
            "type": "web_search_20260209",
            "name": "web_search",
            "max_uses": WEB_SEARCH_MAX_USES,
        }
        tools.append(search)
    return tools


def _output_config[T: BaseModel](request: CallRequest[T], formatted: bool) -> BetaOutputConfigParam:
    if not formatted:
        return {"effort": request.effort}
    return {
        "effort": request.effort,
        "format": {"type": "json_schema", "schema": output_schema(request.output_type)},
    }


def create_args[T: BaseModel](request: CallRequest[T], allow_tools: bool) -> CreateArgs:
    tools = tool_params(request)
    choice: BetaToolChoiceParam | None = None
    if tools:
        choice = {"type": "auto"} if allow_tools else {"type": "none"}
    fallback = request.model in FALLBACK_MODELS
    return CreateArgs(
        model=request.model,
        max_tokens=request.max_tokens,
        system=[{"type": "text", "text": request.system}],
        output_config=_output_config(request, not request.web_search),
        tools=tools,
        tool_choice=choice,
        betas=[FALLBACK_BETA] if fallback else [],
        fallbacks="default" if fallback else None,
    )


def structuring_args[T: BaseModel](request: CallRequest[T]) -> CreateArgs:
    fallback = request.model in FALLBACK_MODELS
    return CreateArgs(
        model=request.model,
        max_tokens=request.max_tokens,
        system=[{"type": "text", "text": request.system}],
        output_config=_output_config(request, True),
        tools=[],
        tool_choice=None,
        betas=[FALLBACK_BETA] if fallback else [],
        fallbacks="default" if fallback else None,
    )


def first_message(text: str) -> list[BetaMessageParam]:
    return [{"role": "user", "content": text}]


def seen_urls(messages: list[BetaMessageParam]) -> list[str]:
    found = [u.rstrip(".,;") for m in messages[1:] for u in URL.findall(str(m["content"]))]
    return list(dict.fromkeys(found))[:MAX_SOURCE_URLS]


def structuring_messages(user: str, notes: str, urls: list[str]) -> list[BetaMessageParam]:
    sources = SOURCES_NOTE + "\n".join(f"- {u}" for u in urls) if urls else ""
    return first_message(user + "\n\n" + STRUCTURING_NOTE.format(notes=notes + sources))


def prompt_chars(args: CreateArgs, messages: list[BetaMessageParam]) -> int:
    return len(str(args.system)) + len(str(args.tools)) + len(str(messages))
