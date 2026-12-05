import asyncio
from collections.abc import Callable, Coroutine, Sequence

from ripple_contracts.errors import BudgetExceeded

type Job = Callable[[], Coroutine[object, object, None]]


def _leaves(error: BaseException) -> list[BaseException]:
    if isinstance(error, BaseExceptionGroup):
        return [leaf for inner in error.exceptions for leaf in _leaves(inner)]
    return [error]


def first_failure(error: BaseExceptionGroup[BaseException]) -> BaseException:
    leaves = _leaves(error)
    budget = [e for e in leaves if isinstance(e, BudgetExceeded)]
    return (budget or leaves)[0]


async def run_together(jobs: Sequence[Job]) -> None:
    try:
        async with asyncio.TaskGroup() as group:
            for job in jobs:
                group.create_task(job())
    except BaseExceptionGroup as error:
        raise first_failure(error) from error
