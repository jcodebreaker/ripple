import anthropic
import structlog
from anthropic.types.beta import (
    BetaMessage,
    BetaMessageParam,
    BetaToolResultBlockParam,
    BetaToolUseBlock,
)
from pydantic import BaseModel, ValidationError

from ripple_contracts.enums import AgentState
from ripple_research.backends.base import (
    CallRequest,
    CallResult,
    ProgressSink,
    ToolExecutor,
    ToolOutcome,
)
from ripple_research.backends.budget import AgentBudget
from ripple_research.backends.charging import SETTLE_GRACE_S, Retry, reserved_call
from ripple_research.backends.pricing import (
    TokenUsage,
    call_ceiling_usd,
    cost_usd,
    priced_model,
    reachable_models,
)
from ripple_research.backends.request import (
    CreateArgs,
    create_args,
    first_message,
    prompt_chars,
    seen_urls,
    structuring_args,
    structuring_messages,
)
from ripple_research.clock import Clock
from ripple_research.errors import (
    AgentFailedError,
    AgentRefusedError,
    AgentTruncatedError,
    CallOverBudgetError,
)
from ripple_research.roles import WEB_SEARCH_MAX_USES

log = structlog.get_logger("ripple_research.live")
SEARCH_TOOLS = frozenset({"edgar_search", "web_search"})
AUTO = {"type": "auto"}


def web_searches(message: BetaMessage) -> int:
    server = message.usage.server_tool_use
    return (server.web_search_requests or 0) if server is not None else 0


def usage_of(message: BetaMessage) -> TokenUsage:
    usage = message.usage
    return TokenUsage(
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_read_tokens=usage.cache_read_input_tokens or 0,
        cache_write_tokens=usage.cache_creation_input_tokens or 0,
    )


def priced_parts(message: BetaMessage, requested: str) -> list[tuple[str, TokenUsage]]:
    served = priced_model(message.model, requested)
    iterations = message.usage.iterations
    if not iterations:
        return [(served, usage_of(message))]
    return [
        (
            priced_model(getattr(item, "model", None), served),
            TokenUsage(
                input_tokens=item.input_tokens,
                output_tokens=item.output_tokens,
                cache_read_tokens=item.cache_read_input_tokens,
                cache_write_tokens=item.cache_creation_input_tokens,
            ),
        )
        for item in iterations
    ]


def message_cost(message: BetaMessage, requested: str) -> tuple[float, int]:
    parts = priced_parts(message, requested)
    searches = TokenUsage(web_searches=web_searches(message))
    cost = sum(cost_usd(model, usage) for model, usage in parts) + cost_usd(requested, searches)
    return cost, sum(usage.output_tokens for _, usage in parts)


def drop_paused_turns(messages: list[BetaMessageParam]) -> None:
    while len(messages) > 1 and messages[-1]["role"] == "assistant":
        messages.pop()


def final_text(message: BetaMessage) -> str:
    return "".join(block.text for block in message.content if block.type == "text")


class LiveSession[T: BaseModel]:
    def __init__(self, request: CallRequest[T], budget: AgentBudget) -> None:
        self.request = request
        self.budget = budget
        self.messages: list[BetaMessageParam] = first_message(request.user)
        self.cost = 0.0
        self.searches = 0
        self.stop: str | None = None
        self.model = request.model


class LiveBackend:
    def __init__(
        self,
        client: anthropic.AsyncAnthropic,
        clock: Clock,
        run_id: str = "",
        settle_grace_s: float = SETTLE_GRACE_S,
    ) -> None:
        self._retry = Retry(attempts=client.max_retries + 1, grace_s=settle_grace_s)
        self._client = client.with_options(max_retries=0)
        self._clock = clock
        self._log = log.bind(run_id=run_id)

    async def aclose(self) -> None:
        await self._client.close()

    async def call[T: BaseModel](
        self, request: CallRequest[T], progress: ProgressSink
    ) -> CallResult[T]:
        session = LiveSession(request, AgentBudget(request.limits, self._clock))
        while True:
            args = create_args(request, allow_tools=session.stop is None)
            try:
                message = await self._turn(session, args, session.messages)
            except CallOverBudgetError:
                if args.tool_choice != AUTO:
                    raise
                session.stop = "the cost cap cannot cover another tool turn"
                drop_paused_turns(session.messages)
                continue
            session.messages.append({"role": "assistant", "content": message.content})
            if message.stop_reason == "pause_turn":
                continue
            if message.stop_reason == "tool_use" and request.tools is not None:
                await self._tools(session, request.tools, message, progress)
                continue
            if request.web_search:
                urls = seen_urls(session.messages)
                notes = structuring_messages(request.user, final_text(message), urls)
                message = await self._turn(session, structuring_args(request), notes)
            return self._result(session, message)

    async def _send(self, args: CreateArgs, messages: list[BetaMessageParam]) -> BetaMessage:
        return await self._client.beta.messages.create(
            model=args.model,
            max_tokens=args.max_tokens,
            system=args.system,
            messages=messages,
            thinking={"type": "adaptive"},
            output_config=args.output_config,
            tools=args.tools if args.tools else anthropic.omit,
            tool_choice=args.tool_choice if args.tool_choice is not None else anthropic.omit,
            betas=args.betas if args.betas else anthropic.omit,
            fallbacks=args.fallbacks if args.fallbacks is not None else anthropic.omit,
        )

    async def _turn[T: BaseModel](
        self, session: LiveSession[T], args: CreateArgs, messages: list[BetaMessageParam]
    ) -> BetaMessage:
        request = session.request
        budget = request.run_budget
        searches = WEB_SEARCH_MAX_USES if request.web_search and args.tool_choice == AUTO else 0
        models = reachable_models(args.model, args.fallbacks)
        ceiling = call_ceiling_usd(prompt_chars(args, messages), args.max_tokens, searches, models)
        message = await reserved_call(
            lambda: self._send(args, messages),
            budget,
            ceiling,
            request.key,
            self._retry,
            lambda sent: message_cost(sent, request.model),
        )
        cost, output_tokens = message_cost(message, request.model)
        session.cost += cost
        session.searches += web_searches(message)
        session.model = priced_model(message.model, request.model)
        session.budget.record_turn(output_tokens, cost)
        self._log.info("model_call", key=request.key, model=session.model, cost_usd=cost)
        if budget is not None:
            budget.release(ceiling, cost, output_tokens)
            budget.check()
        if message.stop_reason == "refusal":
            raise AgentRefusedError(f"{request.key} was declined by the model")
        if message.stop_reason == "max_tokens":
            raise AgentTruncatedError(f"{request.key} ran out of output tokens")
        return message

    async def _tools[T: BaseModel](
        self,
        session: LiveSession[T],
        tools: ToolExecutor,
        message: BetaMessage,
        progress: ProgressSink,
    ) -> None:
        results: list[BetaToolResultBlockParam] = []
        for block in message.content:
            if block.type != "tool_use":
                continue
            outcome = await self._one_tool(session, tools, block, progress)
            results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": outcome.text,
                    "is_error": outcome.is_error,
                }
            )
        session.messages.append({"role": "user", "content": results})
        if session.stop is None:
            session.stop = session.budget.stop_reason()

    async def _one_tool[T: BaseModel](
        self,
        session: LiveSession[T],
        tools: ToolExecutor,
        block: BetaToolUseBlock,
        progress: ProgressSink,
    ) -> ToolOutcome:
        if session.stop is None:
            session.stop = session.budget.stop_reason()
        if session.stop is not None:
            return ToolOutcome(f"Budget reached: {session.stop}. Answer now.", False, True)
        state = AgentState.SEARCHING if block.name in SEARCH_TOOLS else AgentState.READING
        await progress(state, f"Using {block.name}")
        outcome = await tools.execute(block.name, dict(block.input))
        session.budget.record_tool(outcome.new_lead)
        if block.name == "edgar_search":
            session.searches += 1
        return outcome

    def _result[T: BaseModel](self, session: LiveSession[T], message: BetaMessage) -> CallResult[T]:
        request = session.request
        try:
            output = request.output_type.model_validate_json(final_text(message))
        except ValidationError as error:
            raise AgentFailedError(f"{request.key} returned output that does not fit") from error
        return CallResult(
            output=output,
            model=session.model,
            cost_usd=session.cost,
            searches=session.searches,
            stop_reason=session.stop,
        )
