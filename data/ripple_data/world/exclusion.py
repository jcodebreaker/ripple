from collections.abc import Sequence

from ripple_contracts.models import Entity
from ripple_contracts.world import CatalogueRow, Depth
from ripple_data.errors import DataError
from ripple_data.seeding.light_names import GRANDFATHERED, LightNames, company_arm_conflicts
from ripple_data.seeding.models import SeedEvent

__all__ = ["GRANDFATHERED", "company_arm_conflicts"]


class LightNameInCompanyArmError(DataError):
    pass


def check_company_arms(
    entities: Sequence[Entity], events: Sequence[SeedEvent], light: LightNames
) -> None:
    conflicts = company_arm_conflicts(entities, events, light)
    if conflicts:
        raise LightNameInCompanyArmError(
            f"light names may not enter v2.1, v2.2 or any company arm: {conflicts}"
        )


def logo_key(row: CatalogueRow, entities: Sequence[Entity]) -> str:
    if row.depth is Depth.DEEP:
        found = next((e for e in entities if e.yf_symbol == row.symbol), None)
        if found is not None:
            return found.entity_id
    return row.target_id


def newly_added(row: CatalogueRow) -> bool:
    return row.depth is Depth.LIGHT
