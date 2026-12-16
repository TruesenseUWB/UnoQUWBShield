#!/usr/bin/env python3

import argparse
import glob
import json
import os
import re
import socket
import time
import urllib.error
import urllib.request
from typing import Optional

from broker_discovery import resolve_broker


DEFAULT_PROXY_URL = "http://127.0.0.1:8765"
DEFAULT_BROKER_HOST = os.getenv("MQTT_HOST", "truesensertls.local")
DEFAULT_BROKER_PORT = int(os.getenv("MQTT_PORT", "1883"))
DEFAULT_IDENTITY_INTERVAL_SECONDS = 30.0
DEFAULT_RESTART_POLL_SECONDS = 2.0
DEFAULT_DOCKER_SOCKET_PATH = "/var/run/docker.sock"
WIFI_INTERFACE_PREFIXES = ("wlan", "wl")
IGNORED_MAC_PREFIXES = ("00:00:00", "02:42")


def is_wifi_interface(interface: str) -> bool:
    return interface.startswith(WIFI_INTERFACE_PREFIXES)


def read_file(path: str) -> Optional[str]:
    try:
        with open(path, encoding="ascii") as fp:
            return fp.read().strip()
    except OSError:
        return None


def interface_mac(interface: str) -> Optional[str]:
    mac = read_file(f"/sys/class/net/{interface}/address")
    if not mac:
        return None
    mac = mac.lower()
    parts = mac.split(":")
    if len(parts) != 6 or any(len(part) != 2 for part in parts):
        return None
    if mac == "00:00:00:00:00:00" or mac.startswith(IGNORED_MAC_PREFIXES):
        return None
    return mac


def interface_ipv4(interface: str) -> Optional[str]:
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            import fcntl
            import struct

            data = fcntl.ioctl(sock.fileno(), 0x8915, struct.pack("256s", interface[:15].encode()))
            return socket.inet_ntoa(data[20:24])
        finally:
            sock.close()
    except OSError:
        return None


def pick_interface() -> tuple[str, str, Optional[str]]:
    candidates: list[tuple[int, int, str, str, Optional[str]]] = []
    for path in glob.glob("/sys/class/net/*"):
        interface = os.path.basename(path)
        if interface == "lo":
            continue
        if not is_wifi_interface(interface):
            continue

        mac = interface_mac(interface)
        ip = interface_ipv4(interface)
        if not mac:
            continue

        has_ip = 0 if ip else 1
        candidates.append((has_ip, interface, mac, ip))

    if not candidates:
        raise RuntimeError("Could not find a Wi-Fi network interface with MAC address")

    _, interface, mac, ip = sorted(candidates)[0]
    return interface, mac, ip


def identity_payload(broker_host: str, broker_port: int) -> dict:
    interface, mac, fallback_ip = pick_interface()
    # Resolution failure must not prevent delivery of the board identity.
    broker = None
    try:
        if not fallback_ip:
            raise RuntimeError("Wi-Fi interface has no IPv4 address")
        broker = resolve_broker(broker_host, broker_port, fallback_ip)
    except Exception as exc:
        print(f"Broker resolution unavailable: {broker_host}: {exc}", flush=True)
    return {
        "interface": interface,
        "mac": mac,
        "ip": fallback_ip,
        "broker": broker,
    }


def wait_until_ready(proxy_url: str, timeout: float = 120.0) -> None:
    deadline = time.monotonic() + timeout
    last_error: Optional[BaseException] = None

    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{proxy_url.rstrip('/')}/health", timeout=3) as response:
                data = json.loads(response.read().decode("utf-8"))
            if data.get("ok"):
                print(f"Identity proxy is ready at {proxy_url}", flush=True)
                return
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_error = exc
        time.sleep(1.0)

    raise RuntimeError(f"Identity proxy is not ready at {proxy_url}") from last_error


def proxy_health(proxy_url: str) -> dict[str, object]:
    with urllib.request.urlopen(f"{proxy_url.rstrip('/')}/health", timeout=5) as response:
        return json.loads(response.read().decode("utf-8"))


def post_identity(proxy_url: str, payload: dict) -> None:
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        f"{proxy_url.rstrip('/')}/identity",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        data = json.loads(response.read().decode("utf-8"))
    print(f"Posted identity to proxy: {data}", flush=True)


def fetch_restart_request(proxy_url: str) -> Optional[dict[str, object]]:
    with urllib.request.urlopen(f"{proxy_url.rstrip('/')}/watchdog-restart", timeout=5) as response:
        data = json.loads(response.read().decode("utf-8"))
    if not data.get("ok") or not data.get("pending"):
        return None
    request = data.get("request")
    return request if isinstance(request, dict) else None


def parse_restart_target(command: str) -> str:
    prefix = "docker restart "
    if not command.startswith(prefix):
        raise RuntimeError(f"Unsupported restart command: {command}")
    target = command[len(prefix):].strip()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]*", target):
        raise RuntimeError(f"Unsupported restart target: {command}")
    return target


def docker_restart_container(container_name: str) -> None:
    request = (
        f"POST /v1.41/containers/{container_name}/restart HTTP/1.1\r\n"
        "Host: localhost\r\n"
        "Content-Length: 0\r\n"
        "Connection: close\r\n"
        "\r\n"
    ).encode("ascii")

    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.settimeout(30.0)
        sock.connect(DEFAULT_DOCKER_SOCKET_PATH)
        sock.sendall(request)

        response = bytearray()
        while True:
            chunk = sock.recv(4096)
            if not chunk:
                break
            response.extend(chunk)
    finally:
        sock.close()

    header_block, _, body = response.partition(b"\r\n\r\n")
    status_line = header_block.splitlines()[0].decode("ascii", errors="replace")
    try:
        status_code = int(status_line.split()[1])
    except Exception as exc:
        raise RuntimeError(f"Unexpected Docker API response: {status_line}") from exc

    if status_code not in (204, 304):
        body_text = body.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"Docker restart failed: {status_line} body={body_text}")


def execute_restart_request(request: dict[str, object]) -> None:
    command = str(request.get("command", "")).strip()
    request_id = str(request.get("id", "")).strip()
    reason = str(request.get("reason", "")).strip()
    if not command:
        raise RuntimeError(f"Missing restart command for request {request_id or '<unknown>'}")

    container_name = parse_restart_target(command)
    print(
        f"Executing watchdog restart request id={request_id or '<unknown>'}: "
        f"{container_name} reason={reason}",
        flush=True,
    )
    docker_restart_container(container_name)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--proxy-url", default=os.getenv("IDENTITY_PROXY_URL", DEFAULT_PROXY_URL))
    parser.add_argument("--broker-host", default=DEFAULT_BROKER_HOST)
    parser.add_argument("--broker-port", type=int, default=DEFAULT_BROKER_PORT)
    args = parser.parse_args()
    last_payload: Optional[dict] = None
    last_restart_request_id: Optional[str] = None
    next_identity_at = 0.0

    while True:
        try:
            wait_until_ready(args.proxy_url)
            health = proxy_health(args.proxy_url)
            restart_request = fetch_restart_request(args.proxy_url)
            request_id = str(restart_request.get("id", "")).strip() if restart_request else None
            if restart_request and request_id and request_id != last_restart_request_id:
                last_restart_request_id = request_id
                execute_restart_request(restart_request)

            now = time.monotonic()
            if now >= next_identity_at or not health.get("identity_ready"):
                payload = identity_payload(args.broker_host, args.broker_port)
                identity_ready = bool(health.get("identity_ready"))
                # Refresh the broker lease even when IP and MAC are unchanged.
                if payload != last_payload or not identity_ready or payload.get("broker"):
                    post_identity(args.proxy_url, payload)
                    last_payload = dict(payload)
                    if not identity_ready:
                        print("Proxy identity was not ready, forcing identity re-post", flush=True)
                else:
                    print(f"Identity unchanged, skipping proxy update: {payload}", flush=True)
                broker = payload.get("broker")
                interval = min(DEFAULT_IDENTITY_INTERVAL_SECONDS, broker["valid_for_s"] / 2) if broker else 5.0
                next_identity_at = time.monotonic() + interval

            time.sleep(DEFAULT_RESTART_POLL_SECONDS)
        except Exception as exc:
            print(f"Identity brick retrying after error: {type(exc).__name__}: {exc}", flush=True)
            time.sleep(5.0)


if __name__ == "__main__":
    main()
