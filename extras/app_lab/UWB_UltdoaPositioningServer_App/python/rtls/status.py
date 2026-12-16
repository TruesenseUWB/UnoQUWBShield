from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class AnchorStatus(StrEnum):
    ACTIVE = "active"
    IDLE = "idle"
    DOWN = "down"


@dataclass(slots=True)
class _Observation:
    keepalive_at: float | None = None
    uwb_at: float | None = None


class AnchorStatusTracker:
    def __init__(self, uwb_fresh_seconds: float, keepalive_fresh_seconds: float) -> None:
        self._observations: dict[str, _Observation] = {}
        self.configure(uwb_fresh_seconds, keepalive_fresh_seconds)

    def configure(self, uwb_fresh_seconds: float, keepalive_fresh_seconds: float) -> None:
        if uwb_fresh_seconds <= 0 or keepalive_fresh_seconds <= 0:
            raise ValueError("freshness thresholds must be positive")
        self._uwb_fresh_seconds = uwb_fresh_seconds
        self._keepalive_fresh_seconds = keepalive_fresh_seconds

    def register(self, anchor_id: str) -> None:
        self._observations.setdefault(anchor_id, _Observation())

    def observe_keepalive(self, anchor_id: str, at: float) -> None:
        observation = self._observations.setdefault(anchor_id, _Observation())
        observation.keepalive_at = self._latest(observation.keepalive_at, at)

    def observe_uwb(self, anchor_id: str, at: float) -> None:
        observation = self._observations.setdefault(anchor_id, _Observation())
        observation.uwb_at = self._latest(observation.uwb_at, at)

    def snapshot(self, now: float) -> dict[str, AnchorStatus]:
        return {
            anchor_id: self._classify(observation, now)
            for anchor_id, observation in self._observations.items()
        }

    def _classify(self, observation: _Observation, now: float) -> AnchorStatus:
        if self._is_fresh(observation.uwb_at, now, self._uwb_fresh_seconds):
            return AnchorStatus.ACTIVE
        if self._is_fresh(observation.keepalive_at, now, self._keepalive_fresh_seconds):
            return AnchorStatus.IDLE
        return AnchorStatus.DOWN

    @staticmethod
    def _is_fresh(observed_at: float | None, now: float, threshold: float) -> bool:
        return observed_at is not None and 0 <= now - observed_at <= threshold

    @staticmethod
    def _latest(previous: float | None, candidate: float) -> float:
        return candidate if previous is None else max(previous, candidate)
