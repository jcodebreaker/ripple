from ripple_contracts.models import EventPayload, RunDone, RunError


def ends_run(payload: EventPayload) -> bool:
    if isinstance(payload, RunError):
        return not payload.recoverable
    return isinstance(payload, RunDone)
