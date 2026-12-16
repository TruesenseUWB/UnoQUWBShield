#!/usr/bin/env python3
#
# SPDX-License-Identifier: MIT
#
# BLE host brick for the UNO Q NearbyDemo App Lab package.
#
# It uses host BlueZ/D-Bus through bless and forwards BLE events to the App Lab
# proxy.

import argparse
import asyncio
import base64
import glob
import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from queue import Queue
from typing import Any, Optional

from bless import BlessServer
from bless.backends.characteristic import (
    GATTAttributePermissions,
    GATTCharacteristicProperties,
)

try:
    from dbus_next import BusType, Message
    from dbus_next.aio import MessageBus
    from dbus_next.constants import MessageType
except ImportError:
    BusType = None
    Message = None
    MessageBus = None
    MessageType = None


NEARBY_SERVICE_UUID = "48FE3E40-0817-4BB2-8633-3073689C2DBA"
ACCESSORY_CONFIG_UUID = "95E8D9D5-D8EF-4721-9A4E-807375F53328"

CONFIG_SERVICE_UUID = "6E400001-B5A3-F393-E0A9-E50E24DCCA9E"
RX_UUID = "6E400002-B5A3-F393-E0A9-E50E24DCCA9E"
TX_UUID = "6E400003-B5A3-F393-E0A9-E50E24DCCA9E"

DEFAULT_DEVICE_NAME = "TS_DCU150"
DEFAULT_PROXY_URL = "http://127.0.0.1:8765"
PROXY_REQUEST_TIMEOUT = 30
IGNORED_MAC_PREFIXES = ("00:00:00", "02:42")
PREFERRED_INTERFACES = ("wlan", "wl", "eth", "en")


def read_interface_mac(interface_path: str) -> Optional[str]:
    try:
        with open(os.path.join(interface_path, "address"), encoding="ascii") as fp:
            mac = fp.read().strip().lower()
    except OSError:
        return None

    parts = mac.split(":")
    if len(parts) != 6 or any(len(part) != 2 for part in parts):
        return None
    if mac == "00:00:00:00:00:00" or mac.startswith(IGNORED_MAC_PREFIXES):
        return None
    return mac


def board_mac_suffix() -> str:
    candidates: list[tuple[int, str]] = []
    for interface_path in glob.glob("/sys/class/net/*"):
        interface = os.path.basename(interface_path)
        if interface == "lo":
            continue

        mac = read_interface_mac(interface_path)
        if mac is None:
            continue

        priority = 1
        if interface.startswith(PREFERRED_INTERFACES):
            priority = 0
        candidates.append((priority, mac))

    if not candidates:
        return ""

    _, mac = sorted(candidates)[0]
    return "".join(mac.split(":")[-3:]).upper()


def advertised_device_name(base_name: str) -> str:
    base_name = base_name or DEFAULT_DEVICE_NAME
    suffix = board_mac_suffix()
    if not suffix:
        logging.warning("Could not derive board MAC suffix; advertising as %s", base_name)
        return base_name
    return f"{base_name}-{suffix}"


@dataclass
class PeerState:
    peer_id: str
    connected: bool = False
    accessory_config: bytearray = field(default_factory=bytearray)


@dataclass
class ProxyEvent:
    kind: str
    peer_id: str
    payload: Optional[bytearray] = None


class AppProxyClient:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")

    def connect(self, peer_id: str) -> bool:
        return bool(self._post("/nearby/connect", {"peer_id": peer_id}).get("result"))

    def disconnect(self, peer_id: str) -> bool:
        return bool(self._post("/nearby/disconnect", {"peer_id": peer_id}).get("result"))

    def rx(self, peer_id: str, payload: bytearray) -> bytearray:
        response = self._post(
            "/nearby/rx",
            {
                "peer_id": peer_id,
                "payload": base64.b64encode(bytes(payload)).decode("ascii"),
            },
        )
        return bytearray(base64.b64decode(response.get("payload", "").encode("ascii")))

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}{path}",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(
                request,
                timeout=PROXY_REQUEST_TIMEOUT,
            ) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            details = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(
                f"Nearby App Lab proxy returned HTTP {exc.code}: {details}"
            ) from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(
                f"Could not reach Nearby App Lab proxy at {self.base_url}: {exc.reason}"
            ) from exc
        except TimeoutError as exc:
            raise RuntimeError(
                f"Nearby App Lab proxy timed out at {self.base_url}"
            ) from exc

        if "error" in data:
            raise RuntimeError(data["error"])
        return data

    def wait_until_ready(self, timeout: float = 120.0) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        last_error: Optional[BaseException] = None
        next_log = 0.0

        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(f"{self.base_url}/health", timeout=3) as response:
                    data = json.loads(response.read().decode("utf-8"))
                if data.get("ok"):
                    print(
                        "Nearby App Lab proxy is ready at "
                        f"{self.base_url} "
                        f"(event={data.get('last_bridge_event')})",
                        flush=True,
                    )
                    return data
                if time.monotonic() >= next_log:
                    print(
                        "Waiting for Nearby App Lab proxy readiness: "
                        f"ok={data.get('ok')} "
                        f"event={data.get('last_bridge_event')} "
                        f"error={data.get('last_bridge_error', '')}",
                        flush=True,
                    )
                    next_log = time.monotonic() + 10.0
            except (
                ConnectionResetError,
                urllib.error.URLError,
                TimeoutError,
                json.JSONDecodeError,
            ) as exc:
                last_error = exc
                if time.monotonic() >= next_log:
                    print(
                        f"Waiting for Nearby App Lab proxy at {self.base_url}: "
                        f"{type(exc).__name__}: {exc}",
                        flush=True,
                    )
                    next_log = time.monotonic() + 10.0
            time.sleep(1)

        raise RuntimeError(
            f"Nearby App Lab proxy is not ready at {self.base_url}"
        ) from last_error


class NearbyBleHost:
    def __init__(self, device_name: str, proxy: AppProxyClient) -> None:
        self.device_name = device_name or DEFAULT_DEVICE_NAME
        self.proxy = proxy
        self.server: Optional[BlessServer] = None
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.peers: dict[str, PeerState] = {}
        self.last_peer_id: Optional[str] = None
        self.fallback_peer_seq = 0
        self.proxy_events: Queue[Optional[ProxyEvent]] = Queue()
        self.proxy_worker: Optional[threading.Thread] = None
        self.bluez_task: Optional[asyncio.Task] = None
        self.restart_lock: Optional[asyncio.Lock] = None
        self.connected_devices: set[str] = set()
        self.stopping = False

    async def start(self) -> None:
        self.loop = asyncio.get_running_loop()
        self.restart_lock = asyncio.Lock()
        self.proxy_worker = threading.Thread(target=self._proxy_worker, daemon=True)
        self.proxy_worker.start()

        self.server = BlessServer(name=self.device_name)
        self.server.read_request_func = self._read_request
        self.server.write_request_func = self._write_request

        await self.server.add_new_service(CONFIG_SERVICE_UUID)
        await self.server.add_new_characteristic(
            CONFIG_SERVICE_UUID,
            RX_UUID,
            GATTCharacteristicProperties.write
            | GATTCharacteristicProperties.write_without_response,
            bytearray(),
            GATTAttributePermissions.writeable,
        )
        await self.server.add_new_characteristic(
            CONFIG_SERVICE_UUID,
            TX_UUID,
            GATTCharacteristicProperties.notify,
            bytearray(),
            GATTAttributePermissions.readable,
        )

        await self.server.add_new_service(NEARBY_SERVICE_UUID)
        await self.server.add_new_characteristic(
            NEARBY_SERVICE_UUID,
            ACCESSORY_CONFIG_UUID,
            GATTCharacteristicProperties.read,
            bytearray(),
            GATTAttributePermissions.readable,
        )

        await self.server.start()
        self.bluez_task = asyncio.create_task(self._watch_bluez_connections())
        print(f"Nearby BLE advertising as {self.device_name}", flush=True)

    def _peer_id(self, characteristic: Any = None, **kwargs: Any) -> str:
        for value in kwargs.values():
            peer_id = self._stringify_peer(value)
            if peer_id:
                return peer_id

        peer_id = self._stringify_peer(characteristic)
        if peer_id:
            return peer_id

        if self.last_peer_id:
            return self.last_peer_id

        self.fallback_peer_seq += 1
        return f"ble-peer-{self.fallback_peer_seq}"

    def _stringify_peer(self, value: Any) -> Optional[str]:
        if value is None:
            return None

        if isinstance(value, str):
            return value

        for attr in ("address", "device", "path", "client", "central", "peer"):
            if not hasattr(value, attr):
                continue

            attr_value = getattr(value, attr)
            if callable(attr_value):
                continue

            if isinstance(attr_value, str) and attr_value:
                return attr_value

            nested = self._stringify_peer(attr_value)
            if nested:
                return nested

        return None

    def _peer(self, characteristic: Any = None, **kwargs: Any) -> PeerState:
        peer_id = self._peer_id(characteristic, **kwargs)
        peer = self.peers.get(peer_id)
        if peer is None:
            peer = PeerState(peer_id=peer_id)
            self.peers[peer_id] = peer

        if not peer.connected:
            peer.connected = True
            self._enqueue_proxy_event(ProxyEvent("connect", peer.peer_id))

        self.last_peer_id = peer.peer_id
        return peer

    def _read_request(self, characteristic, **kwargs):
        peer = self._peer(characteristic, **kwargs)
        if characteristic.uuid.lower() == ACCESSORY_CONFIG_UUID.lower():
            return peer.accessory_config
        return characteristic.value

    def _write_request(self, characteristic, value, **kwargs) -> None:
        if characteristic.uuid.lower() != RX_UUID.lower():
            return

        peer = self._peer(characteristic, **kwargs)
        self._enqueue_proxy_event(ProxyEvent("rx", peer.peer_id, bytearray(value)))

    def _enqueue_proxy_event(self, event: ProxyEvent) -> None:
        if not self.stopping:
            self.proxy_events.put(event)

    def _proxy_worker(self) -> None:
        while True:
            event = self.proxy_events.get()
            if event is None:
                return

            try:
                if event.kind == "connect":
                    self.proxy.connect(event.peer_id)
                elif event.kind == "disconnect":
                    self.proxy.disconnect(event.peer_id)
                elif event.kind == "rx":
                    assert event.payload is not None
                    payload = self.proxy.rx(event.peer_id, event.payload)
                    if payload and self.loop is not None:
                        self.loop.call_soon_threadsafe(
                            self._publish_payload,
                            event.peer_id,
                            payload,
                        )
                else:
                    logging.warning("Ignoring unknown proxy event %s", event.kind)
            except Exception:
                logging.exception(
                    "Could not process Nearby proxy %s for %s",
                    event.kind,
                    event.peer_id,
                )

    def _publish_payload(self, peer_id: str, payload: bytearray) -> None:
        peer = self.peers.get(peer_id)
        if peer is None:
            return

        if not payload:
            return

        if payload[0] == 0x01:
            peer.accessory_config = payload[1:]
            self._set_value(ACCESSORY_CONFIG_UUID, peer.accessory_config)

        self._set_value(TX_UUID, payload)
        assert self.server is not None
        self.server.update_value(CONFIG_SERVICE_UUID, TX_UUID)

    async def _watch_bluez_connections(self) -> None:
        if MessageBus is None or Message is None or MessageType is None or BusType is None:
            logging.warning("dbus-next is unavailable; BLE disconnect watching is disabled")
            return

        try:
            bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
            match_rule = (
                "type='signal',sender='org.bluez',"
                "interface='org.freedesktop.DBus.Properties',"
                "member='PropertiesChanged',arg0='org.bluez.Device1'"
            )
            await bus.call(
                Message(
                    destination="org.freedesktop.DBus",
                    path="/org/freedesktop/DBus",
                    interface="org.freedesktop.DBus",
                    member="AddMatch",
                    signature="s",
                    body=[match_rule],
                )
            )

            def on_message(message: Message) -> None:
                if message.message_type != MessageType.SIGNAL or len(message.body) < 2:
                    return

                changed = message.body[1]
                connected = changed.get("Connected") if isinstance(changed, dict) else None
                connected_value = getattr(connected, "value", connected)
                if connected_value is True:
                    self.connected_devices.add(message.path)
                    return
                if connected_value is not False:
                    return
                if message.path not in self.connected_devices:
                    return
                self.connected_devices.remove(message.path)

                assert self.loop is not None
                self.loop.create_task(self._handle_ble_disconnect(message.path))

            bus.add_message_handler(on_message)
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            raise
        except Exception:
            logging.exception("BLE disconnect watching stopped")

    async def _handle_ble_disconnect(self, device_path: str) -> None:
        if self.stopping:
            return

        logging.info("BLE central disconnected: %s", device_path)
        for peer in self.peers.values():
            if peer.connected:
                self._enqueue_proxy_event(ProxyEvent("disconnect", peer.peer_id))
                peer.connected = False
                peer.accessory_config.clear()
        self.last_peer_id = None

        await self._restart_advertising()

    async def _restart_advertising(self) -> None:
        if self.server is None or self.restart_lock is None:
            return

        async with self.restart_lock:
            try:
                await asyncio.sleep(0.5)
                await self.server.stop()
                await asyncio.sleep(0.5)
                await self.server.start()
                logging.info(
                    "Nearby BLE advertising restarted as %s",
                    self.device_name,
                )
            except Exception:
                logging.exception("Could not restart Nearby BLE advertising")

    def _set_value(self, char_uuid: str, value: bytearray) -> None:
        assert self.server is not None
        self.server.get_characteristic(char_uuid).value = value

    def stop(self) -> None:
        self.stopping = True
        if self.bluez_task is not None:
            self.bluez_task.cancel()
        for peer in self.peers.values():
            if peer.connected:
                self.proxy_events.put(ProxyEvent("disconnect", peer.peer_id))
                peer.connected = False
        self.proxy_events.put(None)
        if self.proxy_worker is not None:
            self.proxy_worker.join(timeout=5)


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(message)s")

    parser = argparse.ArgumentParser()
    parser.add_argument("--name", default="")
    parser.add_argument("--proxy-url", default=DEFAULT_PROXY_URL)
    args = parser.parse_args()

    proxy = AppProxyClient(args.proxy_url)
    ready = proxy.wait_until_ready()
    base_name = args.name or ready.get("device_name") or DEFAULT_DEVICE_NAME
    host = NearbyBleHost(advertised_device_name(base_name), proxy)
    await host.start()
    try:
        await asyncio.Event().wait()
    finally:
        host.stop()


if __name__ == "__main__":
    asyncio.run(main())
