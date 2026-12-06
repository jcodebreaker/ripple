import hashlib
from dataclasses import dataclass

import numpy as np

from ripple_contracts.enums import Window
from ripple_engine.arrays import FloatArray
from ripple_engine.params.resolve import Kernels

U_EDGE = 1e-15


def _key(name: str) -> int:
    return int(hashlib.sha256(name.encode()).hexdigest()[:16], 16)


class Streams:
    def __init__(self, seed: int) -> None:
        self.seed = seed
        self._root = np.random.SeedSequence(seed)

    def generator(self, name: str) -> np.random.Generator:
        child = np.random.SeedSequence(self._root.entropy, spawn_key=(_key(name),))
        return np.random.Generator(np.random.PCG64(child))

    def uniforms(self, name: str, n: int) -> FloatArray:
        rng = self.generator(name)
        strata = rng.permutation(n).astype(np.float64)
        return np.clip((strata + rng.random(n)) / n, U_EDGE, 1.0 - U_EDGE)

    def normals(self, name: str, shape: tuple[int, int]) -> FloatArray:
        return self.generator(name).standard_normal(shape)


@dataclass(frozen=True)
class Draws:
    n: int
    exposure: FloatArray
    exists: FloatArray
    sign: FloatArray
    reach: FloatArray
    gain: FloatArray
    theme_gain: FloatArray
    priced_in: FloatArray
    magnitude: FloatArray
    z: dict[Window, FloatArray]
    policy_u: FloatArray
    policy_expected: bool
    params: Kernels[FloatArray]
