from __future__ import annotations

import math
from dataclasses import dataclass

from rtls.models import Position


@dataclass(slots=True)
class _TagState:
    position: Position
    updated_at: float


class PositionSmoother:
    def __init__(self, alpha: float, reset_after_seconds: float, jump_reset_m: float) -> None:
        if not 0.0 < alpha <= 1.0:
            raise ValueError("alpha must be greater than 0 and at most 1")
        if reset_after_seconds <= 0 or jump_reset_m <= 0:
            raise ValueError("reset thresholds must be positive")
        self._alpha = alpha
        self._reset_after_seconds = reset_after_seconds
        self._jump_reset_m = jump_reset_m
        self._tags: dict[str, _TagState] = {}

    def update(self, tag_id: str, raw: Position, at: float) -> Position:
        previous = self._tags.get(tag_id)
        if previous is None or self._must_reset(previous, raw, at):
            smooth = raw
        else:
            smooth = Position(
                x=self._blend(previous.position.x, raw.x),
                y=self._blend(previous.position.y, raw.y),
                z=self._blend(previous.position.z, raw.z),
            )
        self._tags[tag_id] = _TagState(smooth, at)
        return smooth

    def reset(self, tag_id: str | None = None) -> None:
        if tag_id is None:
            self._tags.clear()
        else:
            self._tags.pop(tag_id, None)

    def _must_reset(self, previous: _TagState, raw: Position, at: float) -> bool:
        if at - previous.updated_at > self._reset_after_seconds:
            return True
        distance = math.sqrt(
            (raw.x - previous.position.x) ** 2
            + (raw.y - previous.position.y) ** 2
            + (raw.z - previous.position.z) ** 2
        )
        return distance > self._jump_reset_m

    def _blend(self, previous: float, raw: float) -> float:
        return self._alpha * raw + (1.0 - self._alpha) * previous
