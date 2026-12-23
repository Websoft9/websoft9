"""Minimal DNS client used when the container resolver cannot answer.

The platform may run without outbound DNS through the Docker resolver, or behind a network
that only allows queries to specific servers. This module speaks the wire protocol directly
so a fallback resolver can be tried without adding a third-party dependency.
"""

from __future__ import annotations

import os
import random
import socket
import struct

TYPE_A = 1
TYPE_CNAME = 5
TYPE_AAAA = 28

PUBLIC_RESOLVERS = ('223.5.5.5', '1.1.1.1', '8.8.8.8')


def _encode_name(name: str) -> bytes:
    encoded = b''
    for label in [part for part in name.strip('.').split('.') if part]:
        payload = label.encode('idna') if any(ord(char) > 127 for char in label) else label.encode()
        encoded += bytes([len(payload)]) + payload
    return encoded + b'\x00'


def _read_name(data: bytes, offset: int) -> tuple[str, int]:
    labels: list[str] = []
    jumped = False
    resume = offset
    while True:
        length = data[offset]
        if length == 0:
            offset += 1
            break
        if length & 0xC0 == 0xC0:
            pointer = struct.unpack('!H', data[offset : offset + 2])[0] & 0x3FFF
            if not jumped:
                resume = offset + 2
                jumped = True
            offset = pointer
            continue
        labels.append(data[offset + 1 : offset + 1 + length].decode('utf-8', 'ignore'))
        offset += 1 + length
    return '.'.join(labels), (resume if jumped else offset)


def query(domain: str, qtype: int, resolver: str, timeout: float = 2.0) -> tuple[list[tuple[str, str, str]], int, str]:
    """Return ``(records, rcode, resolver)``; records are ``(name, type, value)``."""
    query_id = random.randint(0, 0xFFFF)
    header = struct.pack('!HHHHHH', query_id, 0x0100, 1, 0, 0, 0)
    question = _encode_name(domain) + struct.pack('!HH', qtype, 1)

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        sock.sendto(header + question, (resolver, 53))
        data, _ = sock.recvfrom(4096)

    if len(data) < 12:
        raise OSError('short dns response')

    response_id, flags, question_count, answer_count, _, _ = struct.unpack('!HHHHHH', data[:12])
    if response_id != query_id:
        raise OSError('dns response id mismatch')

    rcode = flags & 0x000F
    offset = 12
    for _ in range(question_count):
        _, offset = _read_name(data, offset)
        offset += 4

    records: list[tuple[str, str, str]] = []
    for _ in range(answer_count):
        name, offset = _read_name(data, offset)
        record_type, _, _, length = struct.unpack('!HHIH', data[offset : offset + 10])
        offset += 10
        rdata = data[offset : offset + length]
        if record_type == TYPE_A and length == 4:
            records.append((name, 'A', socket.inet_ntoa(rdata)))
        elif record_type == TYPE_AAAA and length == 16:
            records.append((name, 'AAAA', socket.inet_ntop(socket.AF_INET6, rdata)))
        elif record_type == TYPE_CNAME:
            target, _ = _read_name(data, offset)
            records.append((name, 'CNAME', target))
        offset += length

    return records, rcode, resolver


def system_resolvers() -> list[str]:
    servers: list[str] = []
    try:
        with open('/etc/resolv.conf', encoding='utf-8') as handle:
            for line in handle:
                parts = line.split()
                if len(parts) >= 2 and parts[0] == 'nameserver':
                    servers.append(parts[1])
    except OSError:
        pass
    return servers


def fallback_resolvers() -> list[str]:
    configured = [item.strip() for item in os.getenv('DNS_SERVERS', '').split(',') if item.strip()]
    return list(dict.fromkeys([*configured, *PUBLIC_RESOLVERS]))


def resolve(domain: str, timeout: float = 2.0) -> tuple[list[str], list[str], list[str], str | None]:
    """Try the system resolver first, then the configured/public fallbacks."""
    for resolver in [*system_resolvers(), *fallback_resolvers()]:
        try:
            a_records, rcode, used = query(domain, TYPE_A, resolver, timeout)
        except (OSError, socket.timeout):
            continue
        if rcode not in (0, 3):
            continue

        a_values = [value for _, record_type, value in a_records if record_type == 'A']
        cname_values = [value for _, record_type, value in a_records if record_type == 'CNAME']
        aaaa_values: list[str] = []
        try:
            aaaa_records, _, _ = query(domain, TYPE_AAAA, resolver, timeout)
            aaaa_values = [value for _, record_type, value in aaaa_records if record_type == 'AAAA']
        except (OSError, socket.timeout):
            pass

        if a_values or cname_values or aaaa_values:
            return a_values, aaaa_values, cname_values, used
        # The resolver answered but had nothing: no point trying other servers.
        return [], [], [], resolver

    return [], [], [], None
