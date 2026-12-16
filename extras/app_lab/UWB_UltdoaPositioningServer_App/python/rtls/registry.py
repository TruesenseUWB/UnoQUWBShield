from __future__ import annotations

import json
import math
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rtls.models import Position


_ANCHOR_ID = re.compile(r"^[0-9a-f]{1,16}$")
_ALLOWED_STREAMS = {"raw", "smooth"}


class ConfigurationError(ValueError):
    """Configuration is missing, malformed, or violates the RTLS validation rules."""


@dataclass(frozen=True, slots=True)
class AnchorDefinition:
    id: str
    position: Position


@dataclass(frozen=True, slots=True)
class StatusConfiguration:
    uwb_fresh_seconds: float
    keepalive_fresh_seconds: float


@dataclass(frozen=True, slots=True)
class MqttOutputConfiguration:
    enabled: bool
    streams: tuple[str, ...]
    raw_topic: str
    smooth_topic: str


@dataclass(frozen=True, slots=True)
class RtlsConfiguration:
    schema_version: int
    dimension: float
    anchors: tuple[AnchorDefinition, ...]
    tag_rate_hz: float
    smoothing_enabled: bool
    status: StatusConfiguration
    mqtt_output: MqttOutputConfiguration
    z_min: float | None = None
    z_max: float | None = None


class AnchorRegistry:
    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> RtlsConfiguration:
        if not self._path.exists():
            raise ConfigurationError(f"configuration does not exist: {self._path}")
        try:
            candidate = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ConfigurationError(f"cannot read configuration: {error}") from error
        return _validate(candidate)

    def replace(self, candidate: Mapping[str, Any]) -> RtlsConfiguration:
        configuration = _validate(candidate)
        encoded = json.dumps(configuration_to_dict(configuration), indent=2, allow_nan=False) + "\n"
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_name(f".{self._path.name}.tmp")
        try:
            with temporary.open("w", encoding="utf-8") as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self._path)
        except OSError as error:
            temporary.unlink(missing_ok=True)
            raise ConfigurationError(f"cannot save configuration: {error}") from error
        return configuration


def _validate(candidate: Mapping[str, Any]) -> RtlsConfiguration:
    try:
        if candidate.get("schema_version") != 1:
            raise ConfigurationError("schema_version must be 1")
        dimension = float(candidate["dimension"])
        if dimension not in (2, 2.5, 3):
            raise ConfigurationError("dimension must be 2, 2.5, or 3")
        dimension = int(dimension) if dimension in (2, 3) else dimension
        z_min = z_max = None
        if dimension == 2.5:
            z_min = _finite(candidate["z_min"], "z_min")
            z_max = _finite(candidate["z_max"], "z_max")
            if z_min > z_max:
                raise ConfigurationError("z_min must be less than or equal to z_max")

        raw_anchors = candidate["anchors"]
        if not isinstance(raw_anchors, list):
            raise ConfigurationError("anchors must be a list")
        anchors: list[AnchorDefinition] = []
        ids: set[str] = set()
        for raw_anchor in raw_anchors:
            anchor_id = str(raw_anchor["id"]).lower()
            if not _ANCHOR_ID.fullmatch(anchor_id):
                raise ConfigurationError(f"invalid anchor ID: {anchor_id}")
            if anchor_id in ids:
                raise ConfigurationError(f"duplicate anchor ID: {anchor_id}")
            ids.add(anchor_id)
            coordinates = tuple(_finite(raw_anchor[name], f"anchor {anchor_id} {name}") for name in ("x", "y", "z"))
            anchors.append(AnchorDefinition(anchor_id, Position(*coordinates)))

        tag_rate_hz = _positive(candidate["tag_rate_hz"], "tag_rate_hz")
        smoothing_enabled = _boolean(candidate["smoothing_enabled"], "smoothing_enabled")

        raw_status = candidate["status"]
        status = StatusConfiguration(
            _positive(raw_status["uwb_fresh_seconds"], "uwb_fresh_seconds"),
            _positive(raw_status["keepalive_fresh_seconds"], "keepalive_fresh_seconds"),
        )

        raw_output = candidate["mqtt_output"]
        streams = tuple(raw_output["streams"])
        if not streams or len(set(streams)) != len(streams) or not set(streams) <= _ALLOWED_STREAMS:
            raise ConfigurationError("MQTT stream selection must contain raw and/or smooth")
        raw_topic = _topic(raw_output["raw_topic"], "raw_topic")
        smooth_topic = _topic(raw_output["smooth_topic"], "smooth_topic")
        if raw_topic == smooth_topic:
            raise ConfigurationError("raw and smooth MQTT topics must differ")
        mqtt_output = MqttOutputConfiguration(
            _boolean(raw_output["enabled"], "mqtt_output.enabled"),
            streams,
            raw_topic,
            smooth_topic,
        )
    except ConfigurationError:
        raise
    except (KeyError, TypeError, ValueError) as error:
        raise ConfigurationError(f"malformed configuration: {error}") from error

    return RtlsConfiguration(1, dimension, tuple(anchors), tag_rate_hz, smoothing_enabled, status, mqtt_output, z_min, z_max)


def _finite(value: Any, name: str) -> float:
    if isinstance(value, bool):
        raise ConfigurationError(f"{name} must be finite")
    number = float(value)
    if not math.isfinite(number):
        raise ConfigurationError(f"{name} must be finite")
    return number


def _positive(value: Any, name: str) -> float:
    number = _finite(value, name)
    if number <= 0:
        raise ConfigurationError(f"{name} must be positive")
    return number


def _boolean(value: Any, name: str) -> bool:
    if not isinstance(value, bool):
        raise ConfigurationError(f"{name} must be boolean")
    return value


def _topic(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip() or "#" in value or "+" in value:
        raise ConfigurationError(f"{name} must be a concrete MQTT topic")
    return value


def configuration_to_dict(configuration: RtlsConfiguration) -> dict[str, Any]:
    return {
        "schema_version": configuration.schema_version,
        "dimension": configuration.dimension,
        "anchors": [
            {
                "id": anchor.id,
                "x": anchor.position.x,
                "y": anchor.position.y,
                "z": anchor.position.z,
            }
            for anchor in configuration.anchors
        ],
        "tag_rate_hz": configuration.tag_rate_hz,
        "smoothing_enabled": configuration.smoothing_enabled,
        "status": {
            "uwb_fresh_seconds": configuration.status.uwb_fresh_seconds,
            "keepalive_fresh_seconds": configuration.status.keepalive_fresh_seconds,
        },
        "mqtt_output": {
            "enabled": configuration.mqtt_output.enabled,
            "streams": list(configuration.mqtt_output.streams),
            "raw_topic": configuration.mqtt_output.raw_topic,
            "smooth_topic": configuration.mqtt_output.smooth_topic,
        },
        **({"z_min": configuration.z_min, "z_max": configuration.z_max} if configuration.dimension == 2.5 else {}),
    }
