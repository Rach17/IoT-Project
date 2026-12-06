"""Bytes on the wire for a run, from the tcpdump sidecar's pcap.

The sidecar shares the simulator container's network namespace and captures at its interface,
so it sees every packet the Stations send (before netem drops any, resends included) and every
packet the Backend sends back. Sizes are Ethernet frame lengths, headers included.
"""

import struct
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel

_MAGICS = {  # the file's first four bytes, read little-endian -> the byte order of the rest
    0xA1B2C3D4: "<",
    0xD4C3B2A1: ">",
    0xA1B23C4D: "<",  # nanosecond timestamps: the same layout
    0x4D3CB2A1: ">",
}
LINKTYPE_ETHERNET = 1
LINKTYPE_LINUX_SLL = 113
_ETHERTYPE_IPV4, _ETHERTYPE_IPV6 = 0x0800, 0x86DD
_TCP = 6


class Wire(BaseModel):
    uplink_bytes: int  # Station to Backend
    downlink_bytes: int
    uplink_packets: int
    downlink_packets: int

    @property
    def total_bytes(self) -> int:
        return self.uplink_bytes + self.downlink_bytes


@dataclass(frozen=True)
class _Segment:
    src_port: int
    dst_port: int


def _tcp_ports(frame: bytes, link_type: int) -> _Segment | None:
    if link_type == LINKTYPE_ETHERNET:
        if len(frame) < 14:
            return None
        (ethertype,) = struct.unpack_from(">H", frame, 12)
        offset = 14
    elif link_type == LINKTYPE_LINUX_SLL:
        if len(frame) < 16:
            return None
        (ethertype,) = struct.unpack_from(">H", frame, 14)
        offset = 16
    else:
        raise ValueError(f"unsupported pcap link type {link_type}")
    if ethertype == _ETHERTYPE_IPV4:
        if len(frame) < offset + 20 or frame[offset + 9] != _TCP:
            return None
        offset += (frame[offset] & 0x0F) * 4
    elif ethertype == _ETHERTYPE_IPV6:
        if len(frame) < offset + 40 or frame[offset + 6] != _TCP:
            return None
        offset += 40
    else:
        return None
    if len(frame) < offset + 4:
        return None
    src, dst = struct.unpack_from(">HH", frame, offset)
    return _Segment(src, dst)


def read_wire(path: Path, server_port: int) -> Wire:
    """Add up the TCP packets to or from `server_port`; anything else (ARP, DNS) is left out."""
    data = path.read_bytes()
    if len(data) < 24:
        raise ValueError(f"{path} is not a pcap file")
    (magic,) = struct.unpack_from("<I", data, 0)
    if magic not in _MAGICS:
        raise ValueError(f"{path} is not a pcap file (pcapng is not supported)")
    order = _MAGICS[magic]
    (link_type,) = struct.unpack_from(order + "I", data, 20)
    up_bytes = down_bytes = up_packets = down_packets = 0
    offset = 24
    while offset + 16 <= len(data):
        _, _, caplen, origlen = struct.unpack_from(order + "IIII", data, offset)
        offset += 16
        frame = data[offset : offset + caplen]
        offset += caplen
        segment = _tcp_ports(frame, link_type)
        if segment is None:
            continue
        if segment.dst_port == server_port:
            up_bytes += origlen
            up_packets += 1
        elif segment.src_port == server_port:
            down_bytes += origlen
            down_packets += 1
    return Wire(
        uplink_bytes=up_bytes,
        downlink_bytes=down_bytes,
        uplink_packets=up_packets,
        downlink_packets=down_packets,
    )
