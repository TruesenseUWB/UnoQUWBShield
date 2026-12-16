#!/usr/bin/env python3
#
# SPDX-License-Identifier: MIT
#
# Arduino UNO Q RouterBridge proxy for the NearbyDemo example.
#
# BLE advertising must run on the UNO Q Linux host because App Lab containers do
# not have access to the host BlueZ D-Bus socket. This process exposes a small
# HTTP API used by the nearby_ble_host brick and forwards requests to the MCU
# sketch through Arduino_RouterBridge.

from arduino.app_utils import *

import base64
import json
import os
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


DEFAULT_DEVICE_NAME = "TS_DCU150"
PROXY_HOST = "0.0.0.0"
PROXY_PORT = int(os.getenv("NEARBY_PROXY_PORT", "8765"))
last_device_name = DEFAULT_DEVICE_NAME
last_bridge_event = "not received"
last_bridge_error = ""


def payload_to_bytearray(payload: str) -> bytearray:
    return bytearray(base64.b64decode(payload.encode("ascii")))


def bytearray_to_payload(payload: Any) -> str:
    return base64.b64encode(bytes(bytearray(payload))).decode("ascii")


def bytearray_to_hex(payload: Any) -> str:
    return bytes(bytearray(payload)).hex()


def hex_to_bytearray(payload: str) -> bytearray:
    return bytearray.fromhex(payload or "")


def bridge_call_with_retry(method: str, *args: Any, timeout: float = 5.0) -> Any:
    deadline = time.monotonic() + timeout
    last_error: BaseException | None = None

    while time.monotonic() < deadline:
        try:
            return Bridge.call(method, *args)
        except Exception as exc:
            last_error = exc
            time.sleep(0.25)

    assert last_error is not None
    raise RuntimeError(f"{method} failed: {type(last_error).__name__}: {last_error!r}") from last_error


def bridge_call_any(
    methods: str | tuple[str, ...],
    *args: Any,
    timeout: float = 5.0,
) -> Any:
    if isinstance(methods, str):
        methods = (methods,)

    errors: list[str] = []
    for method in methods:
        try:
            return bridge_call_with_retry(method, *args, timeout=timeout)
        except Exception as exc:
            errors.append(f"{method}: {type(exc).__name__}: {exc}")
            if "not available" not in str(exc):
                break

    raise RuntimeError("; ".join(errors))


def bridge_status() -> dict[str, Any]:
    try:
        version = bridge_call_with_retry("$/version")
        return {"ok": True, "version": version}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def nearby_ready() -> dict[str, Any]:
    global last_bridge_error
    try:
        result = bridge_call_any(("nearby_ping", "nearby/ping"), timeout=1.0)
        last_bridge_error = ""
        return {"ok": bool(result), "ping": bool(result)}
    except Exception as exc:
        last_bridge_error = f"{type(exc).__name__}: {exc}"
        return {"ok": False, "ping": False, "error": last_bridge_error}


class NearbyProxyHandler(BaseHTTPRequestHandler):
    server_version = "NearbyDemoProxy/1.0"

    def do_GET(self) -> None:
        if self.path == "/health":
            ready = nearby_ready()
            self.send_json(
                {
                    "ok": ready["ok"],
                    "ping": ready["ping"],
                    "device_name": last_device_name,
                    "last_bridge_event": last_bridge_event,
                    "last_bridge_error": last_bridge_error,
                }
            )
            return
        if self.path == "/bridge/status":
            self.send_json(bridge_status())
            return
        self.send_error(404)

    def do_POST(self) -> None:
        try:
            data = self.read_json()
            if self.path == "/nearby/connect":
                print(f"Nearby proxy: connect {data['peer_id']}", flush=True)
                result = bridge_call_any(
                    ("nearby_connect", "nearby/connect"),
                    data["peer_id"],
                )
                self.send_json({"result": bool(result)})
                return

            if self.path == "/nearby/disconnect":
                print(f"Nearby proxy: disconnect {data['peer_id']}", flush=True)
                result = bridge_call_any(
                    ("nearby_disconnect", "nearby/disconnect"),
                    data["peer_id"],
                )
                self.send_json({"result": bool(result)})
                return

            if self.path == "/nearby/rx":
                print(f"Nearby proxy: rx {data['peer_id']}", flush=True)
                response = bridge_call_any(
                    ("nearby_rx", "nearby/rx"),
                    data["peer_id"],
                    bytearray_to_hex(payload_to_bytearray(data["payload"])),
                )
                self.send_json(
                    {"payload": bytearray_to_payload(hex_to_bytearray(response))}
                )
                return

            self.send_error(404)
        except Exception as exc:
            traceback.print_exc()
            self.send_json({"error": str(exc)}, status=500)

    def read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        return json.loads(body.decode("utf-8")) if body else {}

    def send_json(self, data: dict[str, Any], status: int = 200) -> None:
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args: Any) -> None:
        print(f"Nearby proxy: {fmt % args}", flush=True)


def run_proxy() -> None:
    server = ThreadingHTTPServer((PROXY_HOST, PROXY_PORT), NearbyProxyHandler)
    print(f"Nearby proxy listening on {PROXY_HOST}:{PROXY_PORT}", flush=True)
    server.serve_forever()


def nearby_begin(device_name: str = DEFAULT_DEVICE_NAME) -> None:
    global last_bridge_event, last_device_name
    last_device_name = device_name or DEFAULT_DEVICE_NAME
    last_bridge_event = "nearby_begin"
    print(
        f"Nearby BLE host service should advertise as {last_device_name}",
        flush=True,
    )


Bridge.provide("nearby_begin", nearby_begin)
threading.Thread(target=run_proxy, daemon=True).start()

App.run()
