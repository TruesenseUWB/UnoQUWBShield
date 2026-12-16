from __future__ import annotations

from dataclasses import dataclass
import json
import re

PACKET_TOPIC = "uwb/synchronized"
_ID = re.compile(r"^[0-9a-f]{1,16}$")


class PacketDecodeError(ValueError):
    pass


def _identifier(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("identifier must be hexadecimal text")
    value = value.lower().replace(":", "")
    if not _ID.fullmatch(value) or int(value, 16) == 0:
        raise ValueError("invalid identifier")
    return format(int(value, 16), "x")


def _integer(document: dict, key: str, bits: int) -> int:
    value = document[key]
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < 1 << bits:
        raise ValueError(f"invalid integer {key}")
    return value


@dataclass(frozen=True, slots=True)
class UwbPacket:
    receiver_id: str
    sender_id: str
    reference_id: str
    frame_number: int
    rx_timestamp: int


def decode_packet(payload: bytes) -> UwbPacket:
    try:
        if len(payload) > 4096:
            raise ValueError("oversized measurement")
        document = json.loads(payload)
        fields = {'anchor_id', 'tag_id', 'sync_id', 'frame_number', 'rx_timestamp'}
        if not isinstance(document, dict) or set(document) != fields:
            raise ValueError("invalid measurement fields")
        return UwbPacket(
            _identifier(document["anchor_id"]), _identifier(document["tag_id"]),
            _identifier(document["sync_id"]), _integer(document, "frame_number", 32),
            _integer(document, "rx_timestamp", 64),
        )
    except (ValueError, KeyError, TypeError, RecursionError, OverflowError) as error:
        raise PacketDecodeError(f"invalid UWB measurement: {error}") from error
