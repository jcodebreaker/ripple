from collections.abc import Mapping

from ripple_contracts.hashing import shock_content_id
from ripple_contracts.models import Entity, Shock
from ripple_contracts.protocols import KnowledgeBase
from ripple_research.errors import UnsupportedQuestionError
from ripple_research.question.parse import parse_question as parse_offline
from ripple_research.question.shock import apply_overrides as override
from ripple_research.question.shock import build_shock
from ripple_testing.app.fixture_spec import priced_in_for


def _finish(shock: Shock) -> Shock:
    priced = shock.model_copy(update={"priced_in_prior": priced_in_for(shock)})
    return priced.model_copy(update={"shock_id": shock_content_id(priced)})


def parse_question(question: str, kb: KnowledgeBase) -> Shock | None:
    try:
        parsed = parse_offline(question, kb.list_entities())
    except UnsupportedQuestionError:
        return None
    as_of = kb.market_state([parsed.target.entity_id])[0].as_of
    return _finish(build_shock("", question, parsed, as_of))


def apply_overrides(shock: Shock, overrides: Mapping[str, str], target: Entity) -> Shock:
    return _finish(override(shock, target, overrides, ""))
