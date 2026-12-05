import math
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

MATCHED_SEED = 20261205
BAND_COUNT = 3


@dataclass(frozen=True)
class Bands:
    as_of: str
    cut_points: tuple[float, ...]
    members: dict[str, int]
    betas: dict[str, float]

    def to_json(self) -> dict[str, object]:
        return {
            "as_of": self.as_of,
            "cut_points": list(self.cut_points),
            "members": dict(sorted(self.members.items())),
            "beta_theme": {k: round(v, 6) for k, v in sorted(self.betas.items())},
        }

    @classmethod
    def from_json(cls, body: dict[str, object]) -> "Bands":
        cuts = body.get("cut_points")
        members = body.get("members")
        betas = body.get("beta_theme")
        return cls(
            as_of=str(body.get("as_of")),
            cut_points=tuple(float(c) for c in cuts) if isinstance(cuts, list) else (),
            members={str(k): int(v) for k, v in members.items()}
            if isinstance(members, dict)
            else {},
            betas={str(k): float(v) for k, v in betas.items()} if isinstance(betas, dict) else {},
        )

    def band_of(self, beta: float) -> int:
        return sum(1 for cut in self.cut_points if beta > cut)

    def extended(self, ids: list[str], first_beta: Callable[[str], float]) -> "Bands":
        members = dict(self.members)
        for entity_id in ids:
            if entity_id not in members:
                beta = first_beta(entity_id)
                if math.isfinite(beta):
                    members[entity_id] = self.band_of(beta)
        return Bands(self.as_of, self.cut_points, members, self.betas)

    def groups(self) -> list[list[str]]:
        return [
            sorted(k for k, b in self.members.items() if b == band) for band in range(BAND_COUNT)
        ]


def make_bands(betas: dict[str, float], as_of: str) -> Bands:
    known = sorted(((v, k) for k, v in betas.items() if math.isfinite(v)), key=lambda t: t)
    parts = np.array_split(np.arange(len(known)), BAND_COUNT)
    members: dict[str, int] = {}
    cuts: list[float] = []
    for band, positions in enumerate(parts):
        for position in positions:
            members[known[int(position)][1]] = band
        if band < BAND_COUNT - 1 and positions.size:
            cuts.append(known[int(positions[-1])][0])
    return Bands(as_of, tuple(cuts), members, {k: v for v, k in known})


def matched_mappings(bands: Bands, draws: int, seed: int = MATCHED_SEED) -> list[dict[str, str]]:
    rng = np.random.default_rng(seed)
    groups = bands.groups()
    found = []
    for _ in range(draws):
        mapping: dict[str, str] = {}
        for group in groups:
            order = rng.permutation(len(group))
            mapping.update(zip(group, [group[k] for k in order], strict=True))
        found.append(mapping)
    return found
