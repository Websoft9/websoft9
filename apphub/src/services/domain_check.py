"""Domain resolution checks used by the install dialog.

Two layers are covered here:

* local reuse — a hostname already bound to another proxy host on this platform
* public resolution — whether a hostname already points at this platform

The DNS part is best-effort: an environment without outbound DNS reports
``unavailable`` instead of failing the caller, because the check is advisory.
"""

from __future__ import annotations

import ipaddress
import socket
import threading
import time
from dataclasses import dataclass, field
from typing import Iterable, TypedDict

from src.core.exception import CustomException
from src.core.logger import logger

# Short-lived caches: hostnames change while the dialog is open, so entries must expire quickly.
_POSITIVE_TTL = 45.0
_NEGATIVE_TTL = 15.0
_CACHE: dict[str, tuple[float, list[str]]] = {}
_CACHE_LOCK = threading.Lock()
_INSTALL_DOMAIN_LOCK = threading.RLock()
_INSTALL_DOMAINS: dict[str, tuple[object, str]] = {}

_QUERY_TIMEOUT = 2.5
_WILDCARD_PROBE_LABEL = 'w9-probe'
_PRIVATE_SUFFIXES = ('.local', '.lan', '.internal', '.home.arpa', '.corp', '.intranet')

# A hostname behind one of these is proxied; its addresses will never match the platform ones.
_CDN_MARKERS = (
    'cloudflare',
    'akamai',
    'fastly',
    'cloudfront',
    'azureedge',
    'trafficmanager',
    'kunlun',
    'kunlungr',
    'cdngslb',
    'alicdn',
    'qcloud',
    'edgekey',
    'edgesuite',
)


@dataclass
class Resolved:
    a: list[str] = field(default_factory=list)
    aaaa: list[str] = field(default_factory=list)
    cname: list[str] = field(default_factory=list)
    resolver: str | None = None

    def addresses(self) -> set[str]:
        return {*self.a, *self.aaaa}


def normalize_domain(value: str) -> str:
    return value.strip().rstrip('.').lower()


def is_private_suffix(domain: str) -> bool:
    return any(domain.endswith(suffix) for suffix in _PRIVATE_SUFFIXES)


def is_private_address(address: str) -> bool:
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return False
    return parsed.is_private or parsed.is_loopback or parsed.is_link_local


def _cache_get(domain: str, fresh: bool) -> list[str] | None:
    if fresh:
        return None
    with _CACHE_LOCK:
        entry = _CACHE.get(domain)
        if not entry:
            return None
        expires_at, addresses = entry
        if expires_at < time.monotonic():
            _CACHE.pop(domain, None)
            return None
        return list(addresses)


def _cache_put(domain: str, addresses: list[str]) -> None:
    ttl = _POSITIVE_TTL if addresses else _NEGATIVE_TTL
    with _CACHE_LOCK:
        _CACHE[domain] = (time.monotonic() + ttl, list(addresses))


class _SystemLookup(TypedDict, total=False):
    a: list[str]
    cname: list[str]
    error: OSError


def _lookup_system(domain: str) -> Resolved:
    """Resolve through the container resolver with a hard timeout."""
    resolved = Resolved()
    result: _SystemLookup = {}

    def work() -> None:
        try:
            hostname, aliases, addresses = socket.gethostbyname_ex(domain)
            result['a'] = [address for address in addresses if address]
            if hostname and normalize_domain(hostname) != domain:
                result['cname'] = [normalize_domain(hostname)]
            if aliases:
                result['cname'] = [*result.get('cname', []), *[normalize_domain(item) for item in aliases]]
        except socket.gaierror as exc:
            result['error'] = exc
        except OSError as exc:  # pragma: no cover - platform dependent
            result['error'] = exc

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(_QUERY_TIMEOUT)
    if thread.is_alive():
        logger.warning('domain resolve timed out for %s', domain)
        return resolved

    if 'error' in result and not result.get('a'):
        return resolved

    resolved.a = list(result.get('a') or [])
    resolved.cname = [item for item in dict.fromkeys(result.get('cname') or []) if item]
    resolved.resolver = 'system'

    try:
        infos = socket.getaddrinfo(domain, None, socket.AF_INET6, socket.SOCK_STREAM)
        resolved.aaaa = sorted({str(info[4][0]) for info in infos if info[4]})
    except (socket.gaierror, OSError):
        pass

    return resolved


def _lookup(domain: str) -> Resolved:
    """System resolver first; fall back to direct UDP queries when it cannot answer.

    Containers often point at an internal resolver that cannot reach the public internet,
    so the fallback is what makes the check usable on those hosts.
    """
    resolved = _lookup_system(domain)
    if resolved.addresses() or resolved.cname:
        return resolved

    try:
        from src.services import dns_client

        a_values, aaaa_values, cname_values, used = dns_client.resolve(domain)
    except Exception as exc:  # pragma: no cover - network dependent
        logger.warning('fallback dns lookup failed for %s: %s', domain, exc)
        return resolved

    if a_values or aaaa_values or cname_values:
        cname_values = [item for item in dict.fromkeys(cname_values) if normalize_domain(item) != domain]
        return Resolved(a=list(a_values), aaaa=list(aaaa_values), cname=cname_values, resolver=used)
    return resolved


def resolve_host(domain: str, fresh: bool = False) -> Resolved:
    """Cached lookup used both for the expected host and for the checked domains."""
    domain = normalize_domain(domain)
    cached = _cache_get(domain, fresh)
    if cached is not None:
        return Resolved(a=cached)
    resolved = _lookup(domain)
    if resolved.addresses():
        _cache_put(domain, sorted(resolved.addresses()))
    return resolved


def looks_proxied(resolved: Resolved) -> bool:
    haystack = ' '.join([*resolved.cname, *resolved.a, *resolved.aaaa]).lower()
    return any(marker in haystack for marker in _CDN_MARKERS)


def is_cname_of_platform(resolved: Resolved, expected_host: str | None) -> bool:
    if not expected_host:
        return False
    expected = normalize_domain(expected_host)
    return any(item == expected or item.endswith(f'.{expected}') for item in resolved.cname)


@dataclass
class Expected:
    host: str | None = None
    addresses: set[str] = field(default_factory=set)
    source: str | None = None


def resolve_expected(expected_host: str | None, fresh: bool = False) -> Expected:
    """Addresses that stand for this platform; empty means "cannot verify".

    Wildcard deployments usually have no record on the zone apex — only ``*.example.com``
    exists — so the apex is probed through a fixed label before giving up.
    """
    if not expected_host:
        return Expected()

    host = normalize_domain(expected_host)
    resolved = resolve_host(host, fresh=fresh)
    source = 'dns' if resolved.addresses() else None

    if not resolved.addresses() and not is_private_address(host):
        probe = resolve_host(f'{_WILDCARD_PROBE_LABEL}.{host}', fresh=fresh)
        if probe.addresses():
            resolved = probe
            source = 'wildcard'

    return Expected(
        host=host,
        addresses=resolved.addresses(),
        source=source,
    )


def occupied_hosts(exclude_app: str | None = None, exclude_proxy_id: int | None = None) -> dict[str, str]:
    """Hostnames reserved or bound to a proxy host, mapped to their owner."""
    with _INSTALL_DOMAIN_LOCK:
        occupied = {host: owner for host, (_, owner) in _INSTALL_DOMAINS.items()}

    try:
        from src.services.proxy_manager import ProxyManager

        proxy_hosts = ProxyManager().get_proxy_hosts() or []
    except Exception as exc:  # pragma: no cover - depends on external service
        logger.warning('proxy host list unavailable for domain reuse check: %s', exc)
        proxy_hosts = []

    with _INSTALL_DOMAIN_LOCK:
        occupied.update({host: owner for host, (_, owner) in _INSTALL_DOMAINS.items()})
    for proxy_host in proxy_hosts:
        proxy_id = proxy_host.get('proxy_id') or proxy_host.get('id')
        if exclude_proxy_id is not None and str(proxy_id) == str(exclude_proxy_id):
            continue
        owner = str(proxy_host.get('app_id') or proxy_id or '')
        if exclude_app and owner and owner == exclude_app:
            continue
        for domain in proxy_host.get('domain_names') or []:
            if isinstance(domain, str) and domain.strip():
                occupied[normalize_domain(domain)] = owner
    return occupied


def reserve_install_domains(domains: Iterable[str], owner: str) -> object | None:
    hosts = list(dict.fromkeys(normalize_domain(domain) for domain in domains if domain.strip()))
    if not hosts:
        return None
    token = object()
    with _INSTALL_DOMAIN_LOCK:
        occupied = occupied_hosts()
        conflicts = [host for host in hosts if host in occupied]
        if conflicts:
            raise CustomException(409, 'Domain Already In Use', ', '.join(conflicts))
        _INSTALL_DOMAINS.update({host: (token, owner) for host in hosts})
    return token


def release_install_domains(token: object | None) -> None:
    if token is None:
        return
    with _INSTALL_DOMAIN_LOCK:
        for host in [name for name, (holder, _) in _INSTALL_DOMAINS.items() if holder is token]:
            del _INSTALL_DOMAINS[host]


def check_domain(
    domain: str,
    expected: Expected,
    occupied: dict[str, str],
    fresh: bool = False,
) -> tuple[str, Resolved, str | None]:
    """Return ``(status, records, message)`` for a single hostname."""
    domain = normalize_domain(domain)

    if domain in occupied:
        # Only the owner is returned: the caller already shows its own localized sentence, and
        # repeating an English sentence next to it reads like a bug.
        return 'conflict', Resolved(), occupied[domain] or None

    if is_private_suffix(domain):
        return 'skipped', Resolved(), 'Private domain, checked inside the network'

    resolved = resolve_host(domain, fresh=fresh)
    addresses = resolved.addresses()

    if any(is_private_address(address) for address in addresses):
        # Internal hostnames resolve to private addresses and cannot be compared with the
        # platform's public entry.
        return 'skipped', resolved, 'Resolves to a private address'

    if not expected.addresses:
        return 'skipped', resolved, 'Cannot determine this platform address'

    if not addresses:
        return 'not_found', resolved, 'No address record yet'

    if is_cname_of_platform(resolved, expected.host):
        return 'ok', resolved, None

    if addresses & expected.addresses:
        return 'ok', resolved, None

    if looks_proxied(resolved):
        return 'proxied', resolved, 'Behind a CDN, please confirm the origin'

    expected_text = ', '.join(sorted(expected.addresses))
    return 'wrong_target', resolved, f'Expected {expected_text}'


def check_domains(
    domains: Iterable[str],
    expected_host: str | None,
    exclude_app: str | None = None,
    fresh: bool = False,
    exclude_proxy_id: int | None = None,
    availability_only: bool = False,
) -> tuple[Expected, list[tuple[str, str, Resolved, str | None]]]:
    expected = Expected() if availability_only else resolve_expected(expected_host, fresh=fresh)
    occupied = occupied_hosts(exclude_app=exclude_app, exclude_proxy_id=exclude_proxy_id)
    results: list[tuple[str, str, Resolved, str | None]] = []
    seen: set[str] = set()
    for raw in domains:
        if not isinstance(raw, str) or not raw.strip():
            continue
        domain = normalize_domain(raw)
        if domain in seen:
            continue
        seen.add(domain)
        if availability_only:
            status, records, message = ('conflict' if domain in occupied else 'skipped'), Resolved(), occupied.get(domain)
        else:
            status, records, message = check_domain(domain, expected, occupied, fresh=fresh)
        results.append((domain, status, records, message))
    return expected, results
