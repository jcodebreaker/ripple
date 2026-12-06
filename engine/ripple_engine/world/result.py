from collections.abc import Sequence
from typing import Literal

import numpy as np
from pydantic import Field

from ripple_contracts.enums import Stage
from ripple_contracts.world import (
    CHANNEL_UNIT,
    AcrossVersions,
    Channel,
    ChannelUnit,
    Horizon,
    WorldModel,
    WorldMove,
    sorted_unique,
    spread_category,
)
from ripple_contracts.world.base import Name, Sha256
from ripple_engine.arrays import FloatArray
from ripple_engine.errors import InvalidSpecError
from ripple_engine.simulate.quantiles import band, band_quantiles
from ripple_engine.units import PERCENT

SPREAD_HORIZON = Horizon.H5
P14_FLOOR = 0.25
P14_WIDTH_SHARE = 0.025

type BandUnit = Literal["percent", "basis_points"]


def band_unit(channel: Channel | None) -> BandUnit:
    yields = channel is not None and CHANNEL_UNIT[channel] is ChannelUnit.YIELD_CHANGE
    return "basis_points" if yields else "percent"


class WorldTargetBands(WorldModel):
    target_id: Name
    unit: BandUnit
    move: WorldMove


class WorldChannelBands(WorldModel):
    channel: Channel
    unit: BandUnit
    n_eff: float = Field(ge=0.0, allow_inf_nan=False)
    analogue_event_ids: list[Name]
    move: WorldMove


class WorldVersionResult(WorldModel):
    version_id: Name
    spec_hash: Sha256
    engine_version: str
    stage: Stage
    n_runs: int = Field(ge=1)
    seed: int
    n_analogues: int = Field(ge=1)
    targets: list[WorldTargetBands]
    channels: list[WorldChannelBands]

    def target(self, target_id: str) -> WorldMove:
        found = next((t.move for t in self.targets if t.target_id == target_id), None)
        if found is None:
            raise KeyError(target_id)
        return found


class WorldResult(WorldModel):
    event_id: str
    versions: list[WorldVersionResult] = Field(min_length=1)
    across_versions: list[AcrossVersions]

    def version(self, version_id: str) -> WorldVersionResult:
        found = next((v for v in self.versions if v.version_id == version_id), None)
        if found is None:
            raise KeyError(version_id)
        return found


def world_moves(block: FloatArray) -> list[WorldMove]:
    per_horizon = [band_quantiles(block[:, :, h]) * PERCENT for h in range(block.shape[2])]
    return [
        WorldMove(
            h1=band(per_horizon[0][:, i : i + 1]),
            h5=band(per_horizon[1][:, i : i + 1]),
            h20=band(per_horizon[2][:, i : i + 1]),
        )
        for i in range(block.shape[1])
    ]


def _p50(move: WorldMove, horizon: Horizon) -> float:
    return {Horizon.H1: move.h1, Horizon.H5: move.h5, Horizon.H20: move.h20}[horizon].p50[0]


def across_versions(versions: Sequence[WorldVersionResult]) -> list[AcrossVersions]:
    found: dict[str, list[float]] = {}
    for version in versions:
        for target in version.targets:
            found.setdefault(target.target_id, []).append(_p50(target.move, SPREAD_HORIZON))
    return [
        AcrossVersions(target_id=target_id, spread=spread_category(p50s))
        for target_id, p50s in sorted(found.items())
        if len(p50s) > 1
    ]


def p14_tolerance(final: WorldMove, horizon: Horizon) -> float:
    chosen = {Horizon.H1: final.h1, Horizon.H5: final.h5, Horizon.H20: final.h20}[horizon]
    return max(P14_FLOOR, P14_WIDTH_SHARE * (chosen.p90[0] - chosen.p10[0]))


def unconverged_targets(quick: WorldVersionResult, final: WorldVersionResult) -> list[str]:
    same = quick.version_id == final.version_id and quick.spec_hash == final.spec_hash
    ids = [t.target_id for t in final.targets]
    if not same or [t.target_id for t in quick.targets] != ids or not sorted_unique(ids):
        raise InvalidSpecError("convergence compares two runs of the same version spec")
    failed = []
    for fast, slow in zip(quick.targets, final.targets, strict=True):
        gaps = [
            abs(_p50(fast.move, h) - _p50(slow.move, h)) >= p14_tolerance(slow.move, h)
            for h in Horizon
        ]
        if any(gaps):
            failed.append(slow.target_id)
    return failed


def world_converged(quick: WorldVersionResult, final: WorldVersionResult) -> bool:
    return not unconverged_targets(quick, final)


def finite(block: FloatArray) -> bool:
    return bool(np.isfinite(block).all())
