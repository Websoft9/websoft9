import socket
import struct

import pytest

from src.services import dns_client


def _build_response(query_id: int, qname: str, answers: list[tuple[str, str]], rcode: int = 0) -> bytes:
    header = struct.pack('!HHHHHH', query_id, 0x8180 | rcode, 1, len(answers), 0, 0)
    question = dns_client._encode_name(qname) + struct.pack('!HH', dns_client.TYPE_A, 1)

    body = b''
    for record_type, value in answers:
        body += b'\xc0\x0c'
        if record_type == 'A':
            rdata = socket.inet_aton(value)
            body += struct.pack('!HHIH', dns_client.TYPE_A, 1, 60, len(rdata)) + rdata
        else:
            rdata = dns_client._encode_name(value)
            body += struct.pack('!HHIH', dns_client.TYPE_CNAME, 1, 60, len(rdata)) + rdata
    return header + question + body


class _FakeSocket:
    def __init__(self, payload: bytes):
        self.payload = payload
        self.sent_to = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def settimeout(self, _value):
        return None

    def sendto(self, _data, address):
        self.sent_to = address

    def recvfrom(self, _size):
        return self.payload, ('1.1.1.1', 53)


def _patch_socket(monkeypatch, payload: bytes):
    monkeypatch.setattr(dns_client.random, 'randint', lambda _a, _b: 7)
    monkeypatch.setattr(dns_client.socket, 'socket', lambda *args, **kwargs: _FakeSocket(payload))


def test_encode_name():
    assert dns_client._encode_name('www.example.com') == b'\x03www\x07example\x03com\x00'


def test_read_name_follows_compression_pointer():
    # [0] length 3 'www', [4] pointer back to offset 12, [12] 'example.com'
    data = b'\x03www\xc0\x0c' + b'\x00' * 6 + b'\x07example\x03com\x00'
    name, offset = dns_client._read_name(data, 0)
    assert name == 'www.example.com'
    assert offset == 6


def test_query_returns_a_records(monkeypatch):
    payload = _build_response(7, 'app.example.com', [('A', '203.0.113.10')])
    _patch_socket(monkeypatch, payload)

    records, rcode, resolver = dns_client.query('app.example.com', dns_client.TYPE_A, '9.9.9.9')

    assert rcode == 0
    assert resolver == '9.9.9.9'
    assert records == [('app.example.com', 'A', '203.0.113.10')]


def test_query_returns_cname(monkeypatch):
    payload = _build_response(7, 'app.example.com', [('CNAME', 'target.example.net')])
    _patch_socket(monkeypatch, payload)

    records, _, _ = dns_client.query('app.example.com', dns_client.TYPE_A, '9.9.9.9')

    assert records == [('app.example.com', 'CNAME', 'target.example.net')]


def test_query_rejects_mismatched_id(monkeypatch):
    payload = _build_response(99, 'app.example.com', [('A', '203.0.113.10')])
    _patch_socket(monkeypatch, payload)

    with pytest.raises(OSError):
        dns_client.query('app.example.com', dns_client.TYPE_A, '9.9.9.9')


def test_fallback_resolvers_puts_configured_first(monkeypatch):
    monkeypatch.setenv('DNS_SERVERS', '10.0.0.2, 10.0.0.3')

    resolvers = dns_client.fallback_resolvers()

    assert resolvers[:2] == ['10.0.0.2', '10.0.0.3']
    assert '1.1.1.1' in resolvers


def test_resolve_falls_through_to_next_resolver(monkeypatch):
    monkeypatch.setattr(dns_client, 'system_resolvers', lambda: ['127.0.0.11'])
    monkeypatch.setattr(dns_client, 'fallback_resolvers', lambda: ['9.9.9.9'])
    monkeypatch.setattr(dns_client.random, 'randint', lambda _a, _b: 7)

    calls: list[str] = []

    def fake_query(domain, qtype, resolver, timeout=2.0):
        calls.append(resolver)
        if resolver == '127.0.0.11':
            raise socket.timeout('unreachable')
        if qtype == dns_client.TYPE_AAAA:
            return [], 0, resolver
        return [('app.example.com', 'A', '203.0.113.10')], 0, resolver

    monkeypatch.setattr(dns_client, 'query', fake_query)

    a_values, aaaa_values, cname_values, used = dns_client.resolve('app.example.com')

    assert calls[0] == '127.0.0.11'
    assert used == '9.9.9.9'
    assert a_values == ['203.0.113.10']
    assert aaaa_values == []
    assert cname_values == []
