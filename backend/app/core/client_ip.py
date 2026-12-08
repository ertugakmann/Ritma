"""Work out which client IP to rate-limit, without trusting spoofable headers."""
import ipaddress
from collections.abc import Sequence

IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network
IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address

UNKNOWN_CLIENT = "unknown"


def parse_ip(value: str | None) -> IPAddress | None:
    if not value:
        return None
    try:
        ip = ipaddress.ip_address(value.strip())
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped  # ::ffff:1.2.3.4 is the same client as 1.2.3.4
    return ip


def _is_trusted(ip: IPAddress, trusted: Sequence[IPNetwork]) -> bool:
    return any(ip.version == network.version and ip in network for network in trusted)


def _identity(ip: IPAddress) -> str:
    """IPv4: the address. IPv6: its /64, because one customer controls a whole /64
    and could otherwise rotate addresses to dodge a per-address limit."""
    if isinstance(ip, ipaddress.IPv6Address):
        return str(ipaddress.IPv6Network((ip, 64), strict=False))
    return str(ip)


def resolve_client_ip(
    peer: str | None, forwarded_for: str | None, trusted_proxies: Sequence[IPNetwork]
) -> str:
    """The client identity to rate-limit.

    X-Forwarded-For is client-controlled unless it was appended by a proxy we trust, so:
    - If the TCP peer is not a configured trusted proxy (or none are configured), the
      header is ignored and the peer is the client.
    - If it is, walk the header from the right (the hop our proxy appended) and take the
      first address that is not itself a trusted proxy. Anything a client put further
      left is never reached.
    - An unparseable entry stops the walk and falls back to the peer: we don't guess.
    """
    peer_ip = parse_ip(peer)
    if peer_ip is None:
        return UNKNOWN_CLIENT
    if not forwarded_for or not _is_trusted(peer_ip, trusted_proxies):
        return _identity(peer_ip)
    for part in reversed(forwarded_for.split(",")):
        hop = parse_ip(part)
        if hop is None:
            return _identity(peer_ip)
        if not _is_trusted(hop, trusted_proxies):
            return _identity(hop)
    return _identity(peer_ip)  # every hop was a trusted proxy
