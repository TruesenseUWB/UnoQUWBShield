#!/usr/bin/env python3
#
# SPDX-License-Identifier: MIT
#
# RouterBridge MQTT forwarder for the UNO Q UL-TDoA sync anchor.
# The broker is normally supplied by the board-net-identity helper.

from arduino.app_utils import *

from collections import deque
import json
import ipaddress
import math
import os
import re
import socket
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from dataclasses import dataclass
from fcntl import ioctl
from typing import Optional

import paho.mqtt.client as mqtt

GEOMETRY_TOPIC = 'uwb/anchors/config'
NORMALIZED_TOPIC = 'uwb/synchronized'
TDOA_BRIDGE_METHOD = 'uwb_tdoa'
MAX_ANCHORS = 16
_ID = re.compile(r'^[0-9a-fA-F]{1,16}$')


def _identifier(value):
    if not isinstance(value, str):
        raise ValueError('ID must be hexadecimal text')
    value = value.replace(':', '')
    if not _ID.fullmatch(value) or int(value, 16) == 0:
        raise ValueError('Invalid ID')
    return int(value, 16)


class GeometryLatch:
    """Keep and re-deliver the first valid configuration for this process."""
    def __init__(self):
        self._lock = threading.Lock()
        self._wire = None

    def accept(self, payload, self_id):
        with self._lock:
            if self._wire is not None:
                return False
        try:
            if not isinstance(payload, (bytes, str)) or len(payload) > 16384:
                return False
            anchors = json.loads(payload)['anchors']
            if not isinstance(anchors, list) or not 2 <= len(anchors) <= MAX_ANCHORS:
                return False
            ids, records = set(), []
            for anchor in anchors:
                ident = _identifier(anchor['id'])
                if ident in ids:
                    return False
                ids.add(ident)
                coordinates = []
                for key in ('x', 'y', 'z'):
                    raw = anchor[key]
                    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                        return False
                    value = float(raw)
                    if not math.isfinite(value) or abs(value) > 1000000:
                        return False
                    coordinates.append(value)
                records.append(struct.pack('<Qddd', ident, *coordinates))
            if self_id not in ids:
                return False
            wire = bytes([len(records)]) + b''.join(records)
        except (ValueError, KeyError, TypeError, OverflowError, RecursionError, UnicodeDecodeError):
            return False
        with self._lock:
            if self._wire is not None:
                return False
            self._wire = wire
        return True

    def deliver(self, send):
        with self._lock:
            wire = self._wire
        if wire is None:
            return False
        return bool(send(wire))


def normalized_blink_payload(raw):
    """Validate and forward the measurement without altering its timestamp."""
    try:
        if not isinstance(raw, str) or len(raw) > 2048:
            return None
        document = json.loads(raw)
        fields = {'anchor_id', 'tag_id', 'sync_id', 'frame_number', 'rx_timestamp'}
        if not isinstance(document, dict) or set(document) != fields:
            return None
        for key in ('anchor_id', 'tag_id', 'sync_id'):
            _identifier(document[key])
        for key, bits in (('frame_number', 32), ('rx_timestamp', 64)):
            value = document[key]
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < 2**bits:
                return None
        return json.dumps(document, separators=(',', ':'), allow_nan=False)
    except (ValueError, KeyError, TypeError, RecursionError):
        return None


geometry_latch = GeometryLatch()


DEFAULT_KEEPALIVE_TOPIC = "tdoa/keepalive"
DEFAULT_STATUS_TOPIC = "tdoa/internal_status"
DEFAULT_ERROR_TOPIC = "tdoa/internal_error"
DEFAULT_MQTT_PORT = 1883
DEFAULT_MQTT_CONNECT_RETRIES = 10
DEFAULT_MQTT_CONNECT_RETRY_DELAY = 2.0
DEFAULT_MQTT_REDISCOVER_DELAY = 5.0
DEFAULT_IDENTITY_PROXY_HOST = "0.0.0.0"
DEFAULT_IDENTITY_PROXY_PORT = 8765
UWB_MAC_BRIDGE_NAME = "uwb_mac_addr"
UWB_SKETCH_WATCHDOG_BRIDGE_NAME = "uwb_sketch_watchdog"
WIFI_INTERFACE_PREFIXES = ("wlan", "wl")
DEFAULT_SKETCH_WATCHDOG_WARNING_SECONDS = 60.0
DEFAULT_SKETCH_WATCHDOG_FAIL_SECONDS = 120.0
DEFAULT_WATCHDOG_REBOOT_MAX_ATTEMPTS = 3
DEFAULT_WATCHDOG_REBOOT_WINDOW_SECONDS = 720.0
DEFAULT_WATCHDOG_REBOOT_STATE_FILE = "/tmp/uwb_watchdog_reboot_attempts.json"


@dataclass
class NetworkIdentity:
    interface: str
    mac_text: str
    mac_u64: int
    ip: Optional[str]


def env_int(name: str, default: int) -> int:
    value = os.getenv(name)
    return int(value) if value else default


def env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() not in ("0", "false", "no", "off")


def env_float(name: str, default: float) -> float:
    value = os.getenv(name)
    return float(value) if value else default


def default_watchdog_restart_command(app_home: Optional[str]) -> str:
    """App CLI uses the app directory as Compose project, with one main service.

    Without an unambiguous project, fail closed rather than restart another app.
    WATCHDOG_REBOOT_COMMAND remains an explicit override (empty disables it).
    """
    if not app_home:
        return ""
    project = os.path.basename(os.path.normpath(app_home))
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", project):
        return ""
    return f"docker restart {project}-main-1"


def is_wifi_interface(interface: str) -> bool:
    return interface.startswith(WIFI_INTERFACE_PREFIXES)


def mac_text_to_u64(mac_text: str) -> int:
    raw = bytes(int(part, 16) for part in mac_text.split(":"))
    if len(raw) != 6:
        raise ValueError(f"Invalid MAC address: {mac_text}")
    return int.from_bytes(b"\x00\x00" + raw, byteorder="big")


def id_text(value: int) -> str:
    return f"0x{value:016x}"


def compact_mac_text(mac_text: str) -> str:
    return mac_text.replace(":", "").strip().lower()


def identity_from_payload(payload: dict[str, object]) -> NetworkIdentity:
    interface = str(payload["interface"]).strip()
    mac_text = str(payload["mac"]).strip().lower()
    raw_ip = payload.get("ip")
    ip = str(raw_ip).strip() if raw_ip is not None else None
    if ip == "":
        ip = None
    return NetworkIdentity(interface, mac_text, mac_text_to_u64(mac_text), ip)


def push_uwb_mac(mac_text: str) -> None:
    try:
        geometry_latch.deliver(lambda wire: Bridge.call(UWB_MAC_BRIDGE_NAME, mac_text, wire, timeout=2))
    except Exception:
        pass  # The geometry delivery loop retries the same immutable snapshot.


def get_iface_ipv4(iface: str) -> Optional[str]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        data = ioctl(sock.fileno(), 0x8915, struct.pack("256s", iface[:15].encode()))
        return socket.inet_ntoa(data[20:24])
    except OSError:
        return None
    finally:
        sock.close()


def get_iface_mac(iface: str) -> Optional[str]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        data = ioctl(sock.fileno(), 0x8927, struct.pack("256s", iface[:15].encode()))
        return ":".join(f"{byte:02x}" for byte in data[18:24])
    except OSError:
        return None
    finally:
        sock.close()


def pick_identity(interface: Optional[str], broker_host: str, broker_port: int) -> NetworkIdentity:
    if interface:
        if not is_wifi_interface(interface):
            raise RuntimeError(f"Configured MQTT interface is not Wi-Fi: {interface}")
        mac_text = get_iface_mac(interface)
        if not mac_text:
            raise RuntimeError(f"Could not read MAC for interface {interface}")
        ip = get_iface_ipv4(interface)
        return NetworkIdentity(interface, mac_text, mac_text_to_u64(mac_text), ip)

    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect((broker_host, broker_port))
        local_ip = probe.getsockname()[0]
    finally:
        probe.close()

    for _, iface in socket.if_nameindex():
        if not is_wifi_interface(iface):
            continue
        ip = get_iface_ipv4(iface)
        if ip != local_ip:
            continue

        mac_text = get_iface_mac(iface)
        if mac_text:
            return NetworkIdentity(iface, mac_text, mac_text_to_u64(mac_text), ip)

    raise RuntimeError(f"Could not find Wi-Fi interface for local IP {local_ip}")


def make_mqtt_client() -> mqtt.Client:
    try:
        return mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, reconnect_on_failure=False)
    except AttributeError:
        return mqtt.Client(reconnect_on_failure=False)


def mqtt_reason_is_ok(reason_code) -> bool:
    if reason_code == 0:
        return True
    value = getattr(reason_code, "value", None)
    return value == 0


def connect_mqtt(client: mqtt.Client, host: str, port: int, keepalive: int) -> None:
    retries = env_int("MQTT_CONNECT_RETRIES", DEFAULT_MQTT_CONNECT_RETRIES)
    retry_delay = float(os.getenv("MQTT_CONNECT_RETRY_DELAY", DEFAULT_MQTT_CONNECT_RETRY_DELAY))
    last_error: Optional[Exception] = None
    connected = threading.Event()
    failed_reason: list[object] = []

    def on_connect(client: mqtt.Client, userdata, flags, reason_code, properties=None) -> None:
        if mqtt_reason_is_ok(reason_code):
            connected.set()
        else:
            failed_reason.append(reason_code)
            connected.set()

    client.on_connect = on_connect

    for attempt in range(1, retries + 1):
        connected.clear()
        failed_reason.clear()
        if current_broker_endpoint() != (host, port):
            raise RuntimeError("Broker address changed during connection attempts")
        try:
            client.connect(host, port, keepalive)
            client.loop_start()
            if connected.wait(retry_delay):
                if failed_reason:
                    raise RuntimeError(f"MQTT connection rejected: {failed_reason[-1]}")
                return
            client.loop_stop()
            client.disconnect()
            raise TimeoutError("timed out waiting for MQTT CONNACK")
        except OSError as exc:
            last_error = exc
            try:
                client.loop_stop()
                client.disconnect()
            except Exception:
                pass
            print(f"MQTT connect failed ({attempt}/{retries}) to {host}:{port}: {exc}")
            if attempt < retries:
                time.sleep(retry_delay)
        except Exception as exc:
            last_error = exc
            try:
                client.loop_stop()
                client.disconnect()
            except Exception:
                pass
            print(f"MQTT connect failed ({attempt}/{retries}) to {host}:{port}: {exc}")
            if attempt < retries:
                time.sleep(retry_delay)

    raise RuntimeError(f"Could not connect to MQTT broker {host}:{port}") from last_error


configured_mqtt_host = os.getenv("MQTT_HOST")
mqtt_port = env_int("MQTT_PORT", DEFAULT_MQTT_PORT)
keepalive_topic = os.getenv("MQTT_KEEPALIVE_TOPIC", DEFAULT_KEEPALIVE_TOPIC)
status_topic = os.getenv("MQTT_STATUS_TOPIC", DEFAULT_STATUS_TOPIC)
error_topic = os.getenv("MQTT_ERROR_TOPIC", DEFAULT_ERROR_TOPIC)
configured_interface = os.getenv("MQTT_INTERFACE")
configured_anchor_mac = os.getenv("ANCHOR_MAC")
anchor_mac = configured_anchor_mac
hcnt = 0
uwb_cnt = 0
mqtt_lock = threading.Lock()
client: Optional[mqtt.Client] = None
identity: Optional[NetworkIdentity] = None
resolved_broker: Optional[dict] = None
broker_valid_until = 0.0
observed_anchor_id: Optional[int] = None
identity_proxy_port = env_int("IDENTITY_PROXY_PORT", DEFAULT_IDENTITY_PROXY_PORT)
identity_proxy_host = os.getenv("IDENTITY_PROXY_HOST", DEFAULT_IDENTITY_PROXY_HOST)
sketch_watchdog_warning_seconds = env_float(
    "SKETCH_WATCHDOG_WARNING_SECONDS",
    DEFAULT_SKETCH_WATCHDOG_WARNING_SECONDS,
)
sketch_watchdog_fail_seconds = env_float(
    "SKETCH_WATCHDOG_FAIL_SECONDS",
    DEFAULT_SKETCH_WATCHDOG_FAIL_SECONDS,
)
watchdog_reboot_command = os.getenv(
    "WATCHDOG_REBOOT_COMMAND", default_watchdog_restart_command(os.getenv("APP_HOME"))
).strip()
watchdog_reboot_max_attempts = env_int(
    "WATCHDOG_REBOOT_MAX_ATTEMPTS",
    DEFAULT_WATCHDOG_REBOOT_MAX_ATTEMPTS,
)
watchdog_reboot_window_seconds = env_float(
    "WATCHDOG_REBOOT_WINDOW_SECONDS",
    DEFAULT_WATCHDOG_REBOOT_WINDOW_SECONDS,
)
watchdog_reboot_state_file = os.getenv(
    "WATCHDOG_REBOOT_STATE_FILE",
    DEFAULT_WATCHDOG_REBOOT_STATE_FILE,
).strip()
sketch_watchdog_last_at = time.monotonic()
sketch_watchdog_seen = False
sketch_watchdog_counter: Optional[str] = None
sketch_watchdog_warning_sent = False
sketch_watchdog_fail_sent = False
watchdog_restart_suppressed = False
reboot_attempts: deque[float] = deque()
last_pushed_uwb_mac: Optional[str] = None
restart_request: Optional[dict[str, object]] = None


def broker_from_payload(payload: dict) -> Optional[dict]:
    raw = payload.get("broker")
    if raw is None:
        return None
    host = str(raw["host"]).strip()
    address = str(ipaddress.IPv4Address(raw["ip"]))
    port = int(raw["port"])
    valid_for = float(raw["valid_for_s"])
    if not host or not 1 <= port <= 65535 or not math.isfinite(valid_for) or not 0 < valid_for <= 120:
        raise ValueError("Invalid resolved broker payload")
    return {"host": host, "ip": address, "port": port, "valid_for_s": valid_for}


def update_broker(broker: Optional[dict]) -> None:
    global resolved_broker, broker_valid_until
    with mqtt_lock:
        previous = resolved_broker
        resolved_broker = broker
        broker_valid_until = time.monotonic() + broker["valid_for_s"] if broker else 0.0
    if broker != previous:
        print(f"Broker from host helper: {broker}", flush=True)


def current_broker_endpoint() -> tuple[str, int]:
    if configured_mqtt_host:
        return configured_mqtt_host, mqtt_port
    with mqtt_lock:
        if resolved_broker is None or time.monotonic() >= broker_valid_until:
            raise RuntimeError("Waiting for a fresh broker address from host helper")
        return resolved_broker["ip"], resolved_broker["port"]


def update_identity(new_identity: NetworkIdentity) -> None:
    global anchor_mac, identity, last_pushed_uwb_mac
    with mqtt_lock:
        previous_mac = identity.mac_text if identity else None
        identity = new_identity
        if not configured_anchor_mac:
            anchor_mac = new_identity.mac_text
    if new_identity.mac_text != previous_mac and new_identity.mac_text != last_pushed_uwb_mac:
        push_uwb_mac(new_identity.mac_text)
        last_pushed_uwb_mac = new_identity.mac_text
    print(
        f"Updated board identity from host helper: "
        f"{new_identity.interface} {new_identity.mac_text} {new_identity.ip}",
        flush=True,
    )


def publish_status(event: str, severity: str, detail: str, missing_for: Optional[float] = None) -> bool:
    with mqtt_lock:
        active_client = client
        active_identity = identity
        active_anchor_mac = anchor_mac
        active_counter = sketch_watchdog_counter
        active_seen = sketch_watchdog_seen

    if not active_client or not active_client.is_connected():
        print(
            f"Could not publish status event={event} severity={severity}: MQTT not connected",
            flush=True,
        )
        return False

    payload = {
        "severity": severity,
        "detail": detail,
        "sketch_watchdog_seen": active_seen,
        "sketch_watchdog_counter": active_counter,
        "mac": active_identity.mac_text if active_identity else active_anchor_mac,
        "ip": active_identity.ip if active_identity else None,
    }
    result = active_client.publish(error_topic, json.dumps(payload), qos=0, retain=False)
    print(
        f"Published error topic={error_topic} event={event} severity={severity} "
        f"mqtt_mid={result.mid} mqtt_rc={result.rc}",
        flush=True,
    )
    return True


def publish_internal_status(
    active_client: mqtt.Client,
    active_identity: NetworkIdentity,
    active_uwb_cnt: int,
    active_watchdog_seen: bool,
    active_watchdog_counter: Optional[str],
    active_watchdog_last_at: float,
) -> None:
    watchdog_age_s = round(max(0.0, time.monotonic() - active_watchdog_last_at), 1)
    payload = {
        "mac": active_identity.mac_text,
        "ip": active_identity.ip,
        "uwb_cnt": active_uwb_cnt,
        "sketch_watchdog_seen": active_watchdog_seen,
        "sketch_watchdog_age_s": watchdog_age_s,
        "sketch_watchdog_counter": active_watchdog_counter,
    }
    active_client.publish(status_topic, json.dumps(payload), qos=0, retain=False)


def handle_sketch_watchdog(counter: object = None) -> None:
    global sketch_watchdog_last_at, sketch_watchdog_seen, sketch_watchdog_counter
    global sketch_watchdog_warning_sent, sketch_watchdog_fail_sent
    global watchdog_restart_suppressed

    counter_text = None if counter is None else str(counter).strip()
    now = time.monotonic()
    with mqtt_lock:
        sketch_watchdog_last_at = now
        sketch_watchdog_seen = True
        sketch_watchdog_counter = counter_text
        sketch_watchdog_warning_sent = False
        sketch_watchdog_fail_sent = False
        watchdog_restart_suppressed = False


def load_reboot_attempts() -> None:
    if not watchdog_reboot_state_file:
        return

    try:
        with open(watchdog_reboot_state_file, "r", encoding="utf-8") as handle:
            raw_items = json.load(handle)
        reboot_attempts.clear()
        now = time.time()
        for item in raw_items:
            ts = float(item)
            if ts > now + 60.0:
                continue
            reboot_attempts.append(ts)
    except FileNotFoundError:
        return
    except Exception as exc:
        print(f"Could not load watchdog restart state: {type(exc).__name__}: {exc}", flush=True)


def save_reboot_attempts() -> None:
    if not watchdog_reboot_state_file:
        return

    try:
        with open(watchdog_reboot_state_file, "w", encoding="utf-8") as handle:
            json.dump(list(reboot_attempts), handle)
    except Exception as exc:
        print(f"Could not save watchdog restart state: {type(exc).__name__}: {exc}", flush=True)


def prune_reboot_attempts(now: float) -> None:
    while reboot_attempts and now - reboot_attempts[0] > watchdog_reboot_window_seconds:
        reboot_attempts.popleft()
    save_reboot_attempts()


def queue_restart_request(reason: str, missing_for: float) -> bool:
    global restart_request

    if not watchdog_reboot_command:
        print("Watchdog reboot command is empty, skipping restart request", flush=True)
        return False

    request_id = f"watchdog-{int(time.time() * 1000)}"
    with mqtt_lock:
        restart_request = {
            "id": request_id,
            "command": watchdog_reboot_command,
            "reason": reason,
            "missing_for_s": round(missing_for, 1),
            "requested_at": int(time.time()),
        }

    print(
        f"Queued watchdog restart request id={request_id} after missing sketch watchdog for "
        f"{missing_for:.1f}s: {watchdog_reboot_command}",
        flush=True,
    )
    return True


def try_restart_main(reason: str, missing_for: float) -> bool:
    global watchdog_restart_suppressed

    now = time.time()
    prune_reboot_attempts(now)
    if len(reboot_attempts) >= watchdog_reboot_max_attempts:
        watchdog_restart_suppressed = True
        print(
            f"Watchdog reboot suppressed after {len(reboot_attempts)} attempts in "
            f"{watchdog_reboot_window_seconds:g}s window: {reason}",
            flush=True,
        )
        publish_status(
            "sketch_watchdog_reboot_suppressed",
            "critical",
            (
                f"Missing sketch watchdog for {missing_for:.1f}s, but reboot limit "
                f"{watchdog_reboot_max_attempts}/{watchdog_reboot_window_seconds:g}s reached"
            ),
            missing_for,
        )
        return False

    if not watchdog_reboot_command:
        print("Watchdog reboot command is empty, skipping reboot", flush=True)
        return False

    reboot_attempts.append(now)
    save_reboot_attempts()
    watchdog_restart_suppressed = False
    return queue_restart_request(reason, missing_for)


def sketch_watchdog_loop() -> None:
    global sketch_watchdog_warning_sent, sketch_watchdog_fail_sent
    global watchdog_restart_suppressed

    while True:
        time.sleep(5.0)
        now_monotonic = time.monotonic()
        now_wall = time.time()
        prune_reboot_attempts(now_wall)
        with mqtt_lock:
            last_at = sketch_watchdog_last_at
            seen = sketch_watchdog_seen
            warning_sent = sketch_watchdog_warning_sent
            fail_sent = sketch_watchdog_fail_sent
            restart_suppressed = watchdog_restart_suppressed

        if restart_suppressed and len(reboot_attempts) < watchdog_reboot_max_attempts:
            with mqtt_lock:
                sketch_watchdog_warning_sent = False
                sketch_watchdog_fail_sent = False
                watchdog_restart_suppressed = False
                warning_sent = False
                fail_sent = False
            print(
                "Watchdog restart window reopened while sketch watchdog is still missing; "
                "rearming warning/fail notifications",
                flush=True,
            )

        missing_for = now_monotonic - last_at
        if missing_for >= sketch_watchdog_fail_seconds and not fail_sent:
            detail = (
                f"Missing sketch watchdog for {missing_for:.1f}s; reboot will be attempted"
                if seen
                else f"Sketch watchdog was never received after {missing_for:.1f}s; reboot will be attempted"
            )
            publish_status("sketch_watchdog_missing", "critical", detail, missing_for)
            with mqtt_lock:
                sketch_watchdog_fail_sent = True
            try_restart_main(detail, missing_for)
            continue

        if missing_for >= sketch_watchdog_warning_seconds and not warning_sent:
            detail = (
                f"Missing sketch watchdog for {missing_for:.1f}s"
                if seen
                else f"Sketch watchdog was never received after {missing_for:.1f}s"
            )
            publish_status("sketch_watchdog_missing", "warning", detail, missing_for)
            with mqtt_lock:
                sketch_watchdog_warning_sent = True


class IdentityProxyHandler(BaseHTTPRequestHandler):
    server_version = "BoardIdentityProxy/1.0"

    def log_message(self, format: str, *args) -> None:
        return

    def do_GET(self) -> None:
        if self.path == "/watchdog-restart":
            with mqtt_lock:
                active_request = restart_request
            self.send_json({"ok": True, "pending": bool(active_request), "request": active_request})
            return

        if self.path != "/health":
            self.send_error(404)
            return

        with mqtt_lock:
            active_identity = identity
            active_broker = dict(resolved_broker) if resolved_broker else None
            broker_ready = bool(active_broker and time.monotonic() < broker_valid_until)

        self.send_json(
            {
                "ok": True,
                "identity_ready": bool(active_identity),
                "broker_ready": broker_ready,
                "broker": active_broker if broker_ready else None,
                "watchdog": {
                    "restart_command": watchdog_reboot_command,
                    "restart_scope": "main_container",
                },
                "identity": {
                    "interface": active_identity.interface,
                    "mac": active_identity.mac_text,
                    "ip": active_identity.ip,
                }
                if active_identity
                else None,
            }
        )

    def do_POST(self) -> None:
        if self.path != "/identity":
            self.send_error(404)
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            payload = json.loads(raw.decode("utf-8"))
            new_identity = identity_from_payload(payload)
            broker = broker_from_payload(payload)
            update_identity(new_identity)
            update_broker(broker)
            self.send_json({"ok": True, "mac": new_identity.mac_text, "ip": new_identity.ip})
        except Exception as exc:
            self.send_json({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, status=400)

    def send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def identity_proxy_loop() -> None:
    server = ThreadingHTTPServer((identity_proxy_host, identity_proxy_port), IdentityProxyHandler)
    print(
        f"Board identity proxy listening on {identity_proxy_host}:{identity_proxy_port}",
        flush=True,
    )
    server.serve_forever()


def tdoa_blink(raw_payload):
    """Validate and publish a normalized blink measurement."""
    global observed_anchor_id, uwb_cnt
    try:
        with mqtt_lock:
            active_client = client
            active_identity = identity
        if not active_client or not active_client.is_connected() or not active_identity:
            return
        payload = normalized_blink_payload(raw_payload)
        if payload is None:
            return
        publish_topic = NORMALIZED_TOPIC
        anchor_id = int(json.loads(payload)['anchor_id'], 16)
        with mqtt_lock:
            observed_anchor_id = anchor_id
            uwb_cnt += 1
        result = active_client.publish(publish_topic, payload, qos=0, retain=False)
        print(f"Published TDoA topic={publish_topic} anchor_id={id_text(anchor_id)} "
              f"mqtt_mid={result.mid} mqtt_rc={result.rc}", flush=True)
    except Exception as exc:
        print(f"Error publishing TDoA payload: {exc}")


def uwb_keepalive_topic(topic: str):
    global keepalive_topic
    if topic:
        keepalive_topic = topic


def keepalive_loop():
    global hcnt
    
    while True:

        with mqtt_lock:
                active_client = client
                active_identity = identity
                active_anchor_mac = anchor_mac
                active_anchor_id = observed_anchor_id
                active_uwb_cnt = uwb_cnt
                active_watchdog_last_at = sketch_watchdog_last_at
                active_watchdog_seen = sketch_watchdog_seen
                active_watchdog_counter = sketch_watchdog_counter
        
        if active_client and active_client.is_connected() and active_identity:
            hcnt += 1
                
            anchor_identifier = (
                f"{active_anchor_id:012x}"
                if active_anchor_id is not None
                else compact_mac_text(active_anchor_mac or active_identity.mac_text)
            )
            message = {
                "anchorMac": anchor_identifier,
                "mac": active_identity.mac_text,
                "ip": active_identity.ip,
                "hcnt": hcnt,
                "uwb_cnt": active_uwb_cnt,
            }
            active_client.publish(keepalive_topic, json.dumps(message), qos=0, retain=False)
            publish_internal_status(
                active_client,
                active_identity,
                active_uwb_cnt,
                active_watchdog_seen,
                active_watchdog_counter,
                active_watchdog_last_at,
            )
        time.sleep(3)


def geometry_message(_client, _userdata, message):
    if message.topic != GEOMETRY_TOPIC:
        return
    with mqtt_lock:
        own = identity
    if own is not None:
        geometry_latch.accept(message.payload, own.mac_u64)


def geometry_delivery_loop():
    while True:
        try:
            with mqtt_lock:
                own = identity
            if own is not None:
                push_uwb_mac(own.mac_text)
        except Exception:
            # Retry the same frozen snapshot; never notify about later configs.
            pass
        time.sleep(2)


def mqtt_connection_loop():
    global anchor_mac, client, identity, last_pushed_uwb_mac

    rediscover_delay = float(os.getenv("MQTT_REDISCOVER_DELAY", DEFAULT_MQTT_REDISCOVER_DELAY))

    while True:
        new_client: Optional[mqtt.Client] = None
        try:
            broker_host, broker_port = current_broker_endpoint()

            with mqtt_lock:
                new_identity = identity

            if new_identity is None:
                try:
                    new_identity = pick_identity(configured_interface, broker_host, broker_port)
                    print(
                        "Host identity helper not ready yet, using container-visible identity: "
                        f"{new_identity.interface} {new_identity.mac_text} {new_identity.ip}",
                        flush=True,
                    )
                    if new_identity.mac_text != last_pushed_uwb_mac:
                        push_uwb_mac(new_identity.mac_text)
                        last_pushed_uwb_mac = new_identity.mac_text
                except Exception as identity_exc:
                    print(
                        "Host identity helper not ready and container-visible identity is unavailable; "
                        f"waiting for brick identity update: {identity_exc}",
                        flush=True,
                    )

            new_anchor_mac = configured_anchor_mac or (
                new_identity.mac_text if new_identity else None
            )
            new_client = make_mqtt_client()
            new_client.on_message = geometry_message
            connect_mqtt(new_client, broker_host, broker_port, 60)

            with mqtt_lock:
                old_client = client
                client = new_client
                if identity is None and new_identity is not None:
                    identity = new_identity
                anchor_mac = new_anchor_mac

            if old_client:
                old_client.loop_stop()
                old_client.disconnect()

            print(f"MQTT broker: {broker_host}:{broker_port}")
            if new_identity is not None:
                print(
                    f"MQTT interface: {new_identity.interface} {new_identity.mac_text} {new_identity.ip}"
                )
            else:
                print("MQTT interface: waiting for host helper identity")
            print(f"TDoA topic: {NORMALIZED_TOPIC}")
            print(f"Keepalive topic: {keepalive_topic}")

            geometry_subscribed = False
            while new_client.is_connected():
                with mqtt_lock:
                    identity_available = identity is not None
                if identity_available and not geometry_subscribed:
                    result, _mid = new_client.subscribe(GEOMETRY_TOPIC, qos=1)
                    geometry_subscribed = result == mqtt.MQTT_ERR_SUCCESS
                time.sleep(1)
                try:
                    endpoint = current_broker_endpoint()
                except RuntimeError:
                    # A live MQTT connection can survive a temporary mDNS outage.
                    # Expired addresses are never used for a new connection.
                    continue
                if endpoint != (broker_host, broker_port):
                    print("Broker address changed; reconnecting", flush=True)
                    break

            print("MQTT broker disconnected, searching again")
        except Exception as exc:
            print(f"MQTT broker unavailable, retrying in {rediscover_delay:g}s: {exc}")
        finally:
            with mqtt_lock:
                if new_client is not None and client is new_client:
                    client = None

            if new_client is not None:
                new_client.loop_stop()
                try:
                    new_client.disconnect()
                except Exception:
                    pass

            time.sleep(rediscover_delay)


def main() -> None:
    Bridge.provide(TDOA_BRIDGE_METHOD, tdoa_blink)
    Bridge.provide("uwb_keepalive_topic", uwb_keepalive_topic)
    Bridge.provide(UWB_SKETCH_WATCHDOG_BRIDGE_NAME, handle_sketch_watchdog)

    load_reboot_attempts()
    threading.Thread(target=identity_proxy_loop, daemon=True).start()
    threading.Thread(target=mqtt_connection_loop, daemon=True).start()
    threading.Thread(target=geometry_delivery_loop, daemon=True).start()
    threading.Thread(target=keepalive_loop, daemon=True).start()
    threading.Thread(target=sketch_watchdog_loop, daemon=True).start()

    App.run()


if __name__ == "__main__":
    main()
