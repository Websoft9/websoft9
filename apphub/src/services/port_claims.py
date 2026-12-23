PORT_PROTOCOLS = ("tcp", "udp")
PortBinding = tuple[int, str]


def expand_port_claim(value: int | str) -> set[PortBinding]:
    raw_port, separator, protocol = str(value).partition("/")
    if not raw_port.isascii() or not raw_port.isdecimal() or len(raw_port) > 5:
        return set()
    port = int(raw_port)
    if not 1 <= port <= 65535:
        return set()
    if separator:
        return {(port, protocol)} if protocol in PORT_PROTOCOLS else set()
    return {(port, item) for item in PORT_PROTOCOLS}


def declared_port_claims(compose: dict) -> set[str]:
    return {
        mapping.rsplit(":", 2)[-2] + "/" + mapping.rsplit("/", 1)[-1]
        for service in compose["services"].values()
        for mapping in service.get("ports", [])
    }
