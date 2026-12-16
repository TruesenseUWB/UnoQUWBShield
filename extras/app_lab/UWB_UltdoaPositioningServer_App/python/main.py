from __future__ import annotations

import json
import os
from pathlib import Path

from aiohttp import web

from rtls.engine import PositionSolved
from rtls.events import LiveEventHub
from rtls.mqtt import LocalizationOutput, MqttMessageRouter, MqttRuntime
from rtls.registry import AnchorRegistry, RtlsConfiguration
from rtls.runtime import RtlsRuntime
from rtls.status import AnchorStatusTracker
from rtls.web import create_app


def load_configuration(data_path: Path, example_path: Path) -> tuple[AnchorRegistry, RtlsConfiguration]:
    registry = AnchorRegistry(data_path)
    if not data_path.exists():
        candidate = json.loads(example_path.read_text(encoding="utf-8"))
        registry.replace(candidate)
    return registry, registry.load()


if __name__ == "__main__":
    app_root = Path(os.environ.get("APP_ROOT", Path(__file__).parents[1]))
    config_path = Path(os.environ.get("RTLS_CONFIG_PATH", app_root / "data" / "config.json"))
    example_path = app_root / "config" / "config.example.json"
    registry, configuration = load_configuration(config_path, example_path)
    anchor_status = AnchorStatusTracker(
        configuration.status.uwb_fresh_seconds,
        configuration.status.keepalive_fresh_seconds,
    )
    for anchor in configuration.anchors:
        anchor_status.register(anchor.id)

    live_events = LiveEventHub(persistence_path=app_root / "data" / "latest_positions.json")
    output: LocalizationOutput | None = None

    def on_position(stream: str, event: PositionSolved) -> None:
        live_events.publish_position(stream, event.tag_id, event.position)
        if output is not None:
            output.emit(
                stream,
                event.tag_id,
                event.position,
                event.leader_id,
                event.follower_ids,
            )

    runtime = RtlsRuntime(configuration, on_position)
    router = MqttMessageRouter(anchor_status, runtime.ingest)
    mqtt = MqttRuntime(
        router,
        host=os.environ.get("MQTT_HOST", "mqtt-broker"),
        port=int(os.environ.get("MQTT_PORT", "1883")),
    )
    output = LocalizationOutput(registry, mqtt.publish)
    mqtt.publish_geometry(configuration)
    mqtt.start()

    def on_configuration_replaced(updated: RtlsConfiguration) -> None:
        runtime.replace_configuration(updated)
        mqtt.publish_geometry(updated)
    def diagnostics() -> dict[str, object]:
        result = mqtt.diagnostics()
        result["positioning"] = runtime.diagnostics()
        return result

    port = int(os.environ.get("RTLS_WEB_PORT", "80"))
    try:
        web.run_app(
            create_app(
                registry=registry,
                anchor_status=anchor_status,
                live_events=live_events,
                diagnostics=diagnostics,
                on_configuration_replaced=on_configuration_replaced,
            ),
            host="0.0.0.0",
            port=port,
            print=None,
        )
    finally:
        mqtt.stop()
