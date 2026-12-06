from dataclasses import dataclass

from ripple_contracts.registry import Template
from ripple_engine.arrays import FloatArray
from ripple_engine.kernels.layout import Layout
from ripple_engine.params.draws import Draws


@dataclass(frozen=True)
class Context:
    layout: Layout
    template: Template
    draws: Draws
    kept: FloatArray
    base: FloatArray


@dataclass(frozen=True)
class Moves:
    reaction: FloatArray
    drift: FloatArray
