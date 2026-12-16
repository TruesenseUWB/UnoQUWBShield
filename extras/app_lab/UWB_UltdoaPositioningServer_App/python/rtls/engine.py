from __future__ import annotations

from collections import Counter, OrderedDict
from dataclasses import dataclass, field

from rtls.models import Position, TdoaObservation, TdoaProblem
from rtls.packets import UwbPacket, _identifier
from rtls.solver import TdoaSolver


@dataclass(frozen=True, slots=True)
class PositionSolved:
    tag_id: str
    frame_number: int
    position: Position
    rms_m: float
    leader_id: str
    follower_ids: tuple[str, ...]


@dataclass(slots=True)
class _Frame:
    first_at: float
    packets: dict[str, UwbPacket] = field(default_factory=dict)


class RtlsEngine:
    """Assemble complete same-reference frames and solve integer RX differences."""
    def __init__(self, anchors: dict[str, Position], dimension: float,
                 meters_per_tick: float, z_min: float | None = None,
                 z_max: float | None = None, frame_ttl_seconds: float = 5.0,
                 max_pending_frames: int = 1024, solver: TdoaSolver | None = None) -> None:
        if dimension not in (2, 2.5, 3) or frame_ttl_seconds <= 0 or max_pending_frames <= 0:
            raise ValueError("invalid engine configuration")
        self._anchors = {_identifier(k): v for k, v in anchors.items()}
        if len(self._anchors) != len(anchors):
            raise ValueError("duplicate numeric anchor IDs")
        self._dimension, self._z_min, self._z_max = dimension, z_min, z_max
        self._meters_per_tick = meters_per_tick
        self._ttl, self._limit = frame_ttl_seconds, max_pending_frames
        self._solver = solver or TdoaSolver()
        self._frames: OrderedDict[tuple[str, int, str], _Frame] = OrderedDict()
        self._closed: OrderedDict[tuple[str, int], float] = OrderedDict()
        self._counts: Counter[str] = Counter()

    def tick(self, now: float) -> list[PositionSolved]:
        for key, frame in list(self._frames.items()):
            if now - frame.first_at > self._ttl:
                del self._frames[key]
                self._counts["expired_groups"] += 1
                self._close(key[:2], now)
        for key, at in list(self._closed.items()):
            if now - at > self._ttl:
                del self._closed[key]
        return []

    def _close(self, key: tuple[str, int], now: float) -> None:
        self._closed[key] = now
        self._closed.move_to_end(key)
        while len(self._closed) > self._limit:
            self._closed.popitem(last=False)

    def ingest(self, packet: UwbPacket, received_at: float) -> list[PositionSolved]:
        self.tick(received_at)
        self._counts["measurements"] += 1
        if packet.receiver_id not in self._anchors or packet.reference_id not in self._anchors or packet.sender_id in self._anchors:
            self._counts["unknown_or_internal_id"] += 1
            return []
        blink = (packet.sender_id, packet.frame_number)
        if blink in self._closed:
            self._counts["late_duplicates"] += 1
            return []
        key = (*blink, packet.reference_id)
        if key not in self._frames:
            if len(self._frames) >= self._limit:
                evicted, _ = self._frames.popitem(last=False)
                self._close(evicted[:2], received_at)
                self._counts["capacity_evictions"] += 1
            self._frames[key] = _Frame(received_at)
        frame = self._frames[key]
        if packet.receiver_id in frame.packets:
            self._counts["duplicates"] += 1
            return []
        frame.packets[packet.receiver_id] = packet
        if len(frame.packets) != len(self._anchors):
            return []
        del self._frames[key]
        for other in list(self._frames):
            if other[:2] == blink:
                del self._frames[other]
        self._close(blink, received_at)
        leader = frame.packets[packet.reference_id]
        observations = []
        for ident, measurement in frame.packets.items():
            if ident == packet.reference_id:
                continue
            ticks = (leader.rx_timestamp - measurement.rx_timestamp) % (1 << 64)
            if ticks >= 1 << 63:
                ticks -= 1 << 64
            observations.append(TdoaObservation(ident, self._anchors[ident], ticks * self._meters_per_tick))
        if len(observations) < (2 if self._dimension == 2 else 3):
            self._counts["insufficient_geometry"] += 1
            return []
        result = self._solver.solve(TdoaProblem(self._dimension, self._anchors[packet.reference_id],
                                               tuple(observations), None, self._z_min, self._z_max))
        if result is None:
            self._counts["solver_rejected"] += 1
            return []
        self._counts["solved_frames"] += 1
        return [PositionSolved(packet.sender_id, packet.frame_number, result.position,
                               result.rms_m, packet.reference_id,
                               tuple(o.anchor_id for o in observations))]

    def diagnostics(self) -> dict[str, object]:
        return {**self._counts, "pending_groups": len(self._frames),
                "recent_frames": len(self._closed)}
