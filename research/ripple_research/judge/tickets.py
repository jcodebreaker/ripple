from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from ripple_contracts.errors import ValidationFailed

TICKET_GLOB = "*.json"


class Ticket(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    hub: str
    date: date
    direction: Literal["up", "down"]
    earnings: bool
    score_bucket: str

    @property
    def name(self) -> str:
        return f"{self.date.isoformat()}_{self.hub}"


class TicketError(ValidationFailed):
    pass


def read_ticket(path: Path) -> Ticket:
    try:
        ticket = Ticket.model_validate_json(path.read_text("utf-8"))
    except (OSError, ValidationError) as error:
        raise TicketError(f"cannot read ticket {path.name}: {error}") from error
    if path.stem != ticket.name:
        raise TicketError(f"ticket {path.name} does not match its content {ticket.name}")
    return ticket


def read_tickets(directory: Path) -> list[Ticket]:
    tickets = [read_ticket(p) for p in sorted(directory.glob(TICKET_GLOB))]
    return sorted(tickets, key=lambda t: (t.date, t.hub))
