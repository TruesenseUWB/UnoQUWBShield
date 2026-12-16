from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from threading import Lock

import paho.mqtt.client as paho

from rtls.models import Position
from rtls.packets import PACKET_TOPIC, PacketDecodeError, UwbPacket, decode_packet
from rtls.registry import AnchorRegistry, RtlsConfiguration
from rtls.status import AnchorStatusTracker


_ANCHOR_ID = re.compile(r"^[0-9a-f]{1,16}$")
PacketSink = Callable[[UwbPacket, float], None]
Publish = Callable[[str, str], None]


class LocalizationOutput:
    def __init__(self, registry: AnchorRegistry, publish: Publish) -> None:
        self._registry = registry
        self._publish = publish

    def emit(
        self,
        stream: str,
        tag_id: str,
        position: Position,
        leader: str,
        followers: tuple[str, ...],
    ) -> bool:
        if stream not in {"raw", "smooth"}:
            raise ValueError("localization stream must be raw or smooth")
        output = self._registry.load().mqtt_output
        if not output.enabled or stream not in output.streams:
            return False
        topic = output.raw_topic if stream == "raw" else output.smooth_topic
        configuration = self._registry.load()
        document = {
            "tag_id": tag_id,
            "x": position.x,
            "y": position.y,
        }
        if configuration.dimension != 2:
            document["z"] = position.z
        document.update(
            {
                "leader": leader,
                "followers": {
                    str(index): anchor_id
                    for index, anchor_id in enumerate(followers)
                },
            }
        )
        payload = json.dumps(
            document,
            separators=(",", ":"),
        )
        self._publish(topic, payload)
        return True


class MqttMessageRouter:
    def __init__(self, anchor_status: AnchorStatusTracker, packet_sink: PacketSink) -> None:
        self._anchor_status = anchor_status
        self._packet_sink = packet_sink
        self.subscriptions = ((PACKET_TOPIC, 0), ("tdoa/keepalive", 0))
        self._diagnostics_lock = Lock()
        self._diagnostic_counts = {
            "uwb": {"received": 0, "accepted": 0, "rejected": 0},
            "keepalive": {"received": 0, "accepted": 0, "rejected": 0},
            "ignored_topics": 0,
        }

    def handle(self, topic: str, payload: bytes, received_at: float, *, retained: bool = False) -> bool:
        category = {PACKET_TOPIC: "uwb", "tdoa/keepalive": "keepalive"}.get(topic)
        if category is None:
            with self._diagnostics_lock:
                self._diagnostic_counts["ignored_topics"] += 1
            return False

        with self._diagnostics_lock:
            self._diagnostic_counts[category]["received"] += 1
        if retained and topic == PACKET_TOPIC:
            accepted = False
        else:
            accepted = (
                self._handle_packet(payload, received_at)
                if topic == PACKET_TOPIC
                else self._handle_keepalive(payload, received_at)
            )
        with self._diagnostics_lock:
            outcome = "accepted" if accepted else "rejected"
            self._diagnostic_counts[category][outcome] += 1
        return accepted

    def diagnostics(self) -> dict[str, object]:
        with self._diagnostics_lock:
            return {
                "packet_topic": PACKET_TOPIC,
                "uwb": dict(self._diagnostic_counts["uwb"]),
                "keepalive": dict(self._diagnostic_counts["keepalive"]),
                "ignored_topics": self._diagnostic_counts["ignored_topics"],
            }

    def _handle_packet(self, payload: bytes, received_at: float) -> bool:
        try:
            packet = decode_packet(payload)
        except PacketDecodeError:
            return False
        self._anchor_status.observe_uwb(packet.receiver_id, received_at)
        self._packet_sink(packet, received_at)
        return True

    def _handle_keepalive(self, payload: bytes, received_at: float) -> bool:
        try:
            document = json.loads(payload)
            if not isinstance(document, dict):
                return False
            raw_id = document["anchorMac"]
            anchor_id = str(raw_id).strip().lower().replace(":", "")
        except (json.JSONDecodeError, KeyError, TypeError, UnicodeDecodeError):
            return False
        if not _ANCHOR_ID.fullmatch(anchor_id):
            return False
        self._anchor_status.observe_keepalive(anchor_id, received_at)
        return True


class MqttRuntime:
    def __init__(
        self,
        router: MqttMessageRouter,
        host: str = "mqtt-broker",
        port: int = 1883,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._router = router
        self._host = host
        self._port = port
        self._clock = clock
        self._diagnostics_lock = Lock()
        self._connected = False
        self._connections = 0
        self._disconnects = 0
        self._client = paho.Client(
            paho.CallbackAPIVersion.VERSION2,
            client_id="truesense-rtls-server",
        )
        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._client.on_message = self._on_message
        self._geometry_lock = Lock()
        self._geometry_payload: str | None = None

    def start(self) -> None:
        self._client.connect_async(self._host, self._port, keepalive=30)
        self._client.loop_start()

    def stop(self) -> None:
        self._client.disconnect()
        self._client.loop_stop()

    def publish(self, topic: str, payload: str) -> None:
        self._client.publish(topic, payload, qos=0, retain=False)

    def publish_geometry(self, configuration: RtlsConfiguration) -> None:
        payload = json.dumps({'anchors': [
            {'id': a.id, 'x': a.position.x, 'y': a.position.y, 'z': a.position.z}
            for a in configuration.anchors
        ]}, separators=(',', ':'), allow_nan=False)
        with self._geometry_lock:
            self._geometry_payload = payload
            self._client.publish('uwb/anchors/config', payload, qos=1, retain=True)

    def diagnostics(self) -> dict[str, object]:
        with self._diagnostics_lock:
            mqtt = {
                "connected": self._connected,
                "connections": self._connections,
                "disconnects": self._disconnects,
            }
        return {"mqtt": mqtt, "input": self._router.diagnostics()}

    def _on_connect(
        self,
        client: paho.Client,
        _userdata: object,
        _flags: object,
        reason_code: object,
        _properties: object,
    ) -> None:
        if not getattr(reason_code, "is_failure", False):
            with self._diagnostics_lock:
                self._connected = True
                self._connections += 1
            client.subscribe(list(self._router.subscriptions))
            with self._geometry_lock:
                if self._geometry_payload is not None:
                    client.publish('uwb/anchors/config', self._geometry_payload, qos=1, retain=True)

    def _on_disconnect(
        self,
        _client: paho.Client,
        _userdata: object,
        _disconnect_flags: object,
        _reason_code: object,
        _properties: object,
    ) -> None:
        with self._diagnostics_lock:
            if self._connected:
                self._disconnects += 1
            self._connected = False

    def _on_message(
        self,
        _client: paho.Client,
        _userdata: object,
        message: paho.MQTTMessage,
    ) -> None:
        self._router.handle(message.topic, message.payload, self._clock(), retained=message.retain)
