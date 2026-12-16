from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Position:
    x: float
    y: float
    z: float = 0.0


@dataclass(frozen=True, slots=True)
class TdoaObservation:
    anchor_id: str
    anchor: Position
    range_difference_m: float


@dataclass(frozen=True, slots=True)
class TdoaProblem:
    dimension: float
    leader: Position
    observations: tuple[TdoaObservation, ...]
    initial_guess: Position | None = None
    z_min: float | None = None
    z_max: float | None = None

    def __post_init__(self) -> None:
        if self.dimension not in (2, 2.5, 3):
            raise ValueError("dimension must be 2, 2.5, or 3")
        if self.dimension == 2.5 and (self.z_min is None or self.z_max is None or self.z_min > self.z_max):
            raise ValueError("2.5D requires z_min <= z_max")


@dataclass(frozen=True, slots=True)
class PositionResult:
    position: Position
    rms_m: float
    iterations: int
