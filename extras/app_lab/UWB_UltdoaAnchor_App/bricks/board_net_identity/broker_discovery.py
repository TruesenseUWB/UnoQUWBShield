"""Resolve broker IPv4 addresses on the host network, without a local daemon.

.local names use RFC 6762 section 5.1 one-shot mDNS queries: a multicast
question from an ephemeral port, with a unicast answer from the responder.
"""

import ipaddress
import socket
import time

import dns.exception
import dns.flags
import dns.message
import dns.name
import dns.rdatatype


def mdns_ipv4(host: str, source_ip: str, timeout: float = 2.0) -> tuple[str, int]:
    name = dns.name.from_text(host)
    query = dns.message.make_query(name, "A")
    query.flags = 0
    deadline = time.monotonic() + timeout
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind((source_ip, 0))
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(source_ip))
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
        sock.sendto(query.to_wire(), ("224.0.0.251", 5353))
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"No mDNS IPv4 answer for {host}")
            sock.settimeout(remaining)
            packet, sender = sock.recvfrom(9000)
            if sender[1] != 5353:
                continue
            try:
                response = dns.message.from_wire(packet)
            except dns.exception.DNSException:
                continue
            if response.id != query.id or not response.flags & dns.flags.QR or response.rcode():
                continue
            for rrset in response.answer:
                if (rrset.name == name and rrset.rdtype == dns.rdatatype.A
                        and rrset.rdclass == 1 and rrset.ttl > 0):
                    return sorted(record.address for record in rrset)[0], rrset.ttl


def resolve_broker(host: str, port: int, source_ip: str) -> dict:
    host = host.strip().rstrip(".")
    if not host or not 1 <= port <= 65535:
        raise ValueError("Broker hostname and port must be valid")
    try:
        address = str(ipaddress.IPv4Address(host))
        ttl = 60
    except ipaddress.AddressValueError:
        if host.lower().endswith(".local"):
            address, ttl = mdns_ipv4(host, source_ip)
        else:
            # Ordinary DNS names are supported as an alternative to mDNS.
            addresses = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
            address, ttl = addresses[0][4][0], 60
    return {"host": host, "ip": address, "port": port, "valid_for_s": min(ttl, 60)}
