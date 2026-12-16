from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from threading import RLock

from rtls.engine import PositionSolved, RtlsEngine
from rtls.packets import UwbPacket
from rtls.registry import RtlsConfiguration
from rtls.smoothing import PositionSmoother


UWB_SECONDS_PER_TICK = 15.65e-12
SPEED_OF_LIGHT_M_S = 299_792_458.0
METERS_PER_TICK = UWB_SECONDS_PER_TICK * SPEED_OF_LIGHT_M_S
PositionSink = Callable[[str, PositionSolved], None]


class RtlsRuntime:
    def __init__(self, configuration: RtlsConfiguration, position_sink: PositionSink) -> None:
        self._lock = RLock()
        self._sink = position_sink
        self._smoother = PositionSmoother(alpha=0.35, reset_after_seconds=3.0, jump_reset_m=5.0)
        self.replace_configuration(configuration)

    def replace_configuration(self, configuration: RtlsConfiguration) -> None:
        with self._lock:
            self._engine = RtlsEngine(
                {a.id: a.position for a in configuration.anchors}, configuration.dimension,
                METERS_PER_TICK, configuration.z_min, configuration.z_max)
            self._smoother.reset()
            self._smoothing = configuration.smoothing_enabled

    def ingest(self, packet: UwbPacket, received_at: float) -> None:
        with self._lock:
            for event in self._engine.ingest(packet, received_at):
                self._sink("raw", event)
                if self._smoothing:
                    position = self._smoother.update(event.tag_id, event.position, received_at)
                    self._sink("smooth", replace(event, position=position))

    def diagnostics(self) -> dict[str, object]:
        with self._lock:
            return self._engine.diagnostics()
