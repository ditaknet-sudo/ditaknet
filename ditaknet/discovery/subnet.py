"""Private subnet detection and validation."""

from __future__ import annotations

import ipaddress
import json
import os
import socket
from pathlib import Path
from typing import Iterable

import psutil

# RFC1918 + link-local; public ranges are rejected for scanning.
_PRIVATE_NETWORKS = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("169.254.0.0/16"),
)
_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")

# Typical Docker / VM bridge pools that hide the real host LAN.
_CONTAINER_BRIDGE_NETWORKS = (
    ipaddress.ip_network("172.17.0.0/16"),  # docker0 default
    ipaddress.ip_network("172.18.0.0/16"),  # compose project networks
    ipaddress.ip_network("172.19.0.0/16"),
    ipaddress.ip_network("172.20.0.0/16"),
    ipaddress.ip_network("172.21.0.0/16"),
    ipaddress.ip_network("192.168.65.0/24"),  # Docker Desktop Linux VM
    ipaddress.ip_network("192.168.99.0/24"),  # legacy docker-machine
)

_CONTAINER_IFACE_PREFIXES = (
    "docker",
    "br-",
    "veth",
    "cni",
    "flannel",
    "weave",
    "virbr",
    "vnet",
    "podman",
    "nerdctl",
)

_DEFAULT_SUBNET_BY_TYPE = {
    "192.168": "192.168.1.0/24",
    "10": "10.0.0.0/24",
    "172": "172.16.0.0/24",
}


def is_private_ip(ip: str) -> bool:
    """Return True if *ip* is a private/link-local address."""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(addr in net for net in _PRIVATE_NETWORKS)


def private_ip_address(value: str) -> ipaddress.IPv4Address | None:
    """Return a private IPv4 address from *value*, or None for hostnames/public IPs."""
    try:
        addr = ipaddress.ip_address(value.strip())
    except ValueError:
        return None
    if addr.version != 4 or not is_private_ip(str(addr)):
        return None
    return addr


def private_ip_network(value: str, prefix: int = 24) -> str | None:
    """Infer a private IPv4 network for a device address."""
    addr = private_ip_address(value)
    if not addr:
        return None
    return str(ipaddress.ip_network(f"{addr}/{prefix}", strict=False))


def address_in_subnet(address: str, cidr: str) -> bool:
    """Return True when a private IPv4 address belongs to *cidr*."""
    addr = private_ip_address(address)
    if not addr:
        return False
    try:
        network = ipaddress.ip_network(cidr, strict=False)
    except ValueError:
        return False
    return addr in network


def subnet_within(candidate: str, allowed: str) -> bool:
    """Return True when candidate is inside or equal to allowed."""
    try:
        candidate_net = ipaddress.ip_network(candidate, strict=False)
        allowed_net = ipaddress.ip_network(allowed, strict=False)
    except ValueError:
        return False
    return candidate_net.subnet_of(allowed_net)


def is_private_subnet(cidr: str) -> bool:
    """Return True when *cidr* is a private network (RFC1918 / link-local).

    Any private prefix length is accepted (/8 … /32), including single-host /32.
    """
    try:
        network = ipaddress.ip_network(cidr, strict=False)
    except ValueError:
        return False
    return bool(network.is_private)


def is_cgnat_subnet(cidr: str) -> bool:
    """Return True when *cidr* is inside the CGNAT carrier-grade range."""
    try:
        network = ipaddress.ip_network(cidr, strict=False)
    except ValueError:
        return False
    return network.subnet_of(_CGNAT_NETWORK)


def suggest_subnet_for_type(network_type: str, local_subnets: list[str]) -> str:
    """Suggest a default private subnet for setup based on network type."""
    prefix = {"192.168": "192.168.", "10": "10.", "172": "172."}.get(network_type, "")
    if prefix and local_subnets:
        matching = [s for s in local_subnets if s.startswith(prefix)]
        if matching:
            return pick_primary_subnet(matching)
    if local_subnets:
        return pick_primary_subnet(local_subnets)
    return _DEFAULT_SUBNET_BY_TYPE.get(network_type, "192.168.1.0/24")


def subnet_host_count(cidr: str) -> int:
    """Count usable host addresses in a CIDR (for license limits)."""
    network = ipaddress.ip_network(cidr, strict=False)
    if network.version == 4 and network.prefixlen >= 31:
        return network.num_addresses
    if network.version == 4:
        return max(network.num_addresses - 2, 0)
    return network.num_addresses


def prefix_length(cidr: str) -> int:
    return ipaddress.ip_network(cidr, strict=False).prefixlen


def _is_container_iface(name: str) -> bool:
    lower = (name or "").lower()
    if lower in {"lo", "lo0"}:
        return True
    return any(lower.startswith(prefix) for prefix in _CONTAINER_IFACE_PREFIXES)


def is_likely_container_subnet(cidr: str) -> bool:
    """Return True for Docker/VM bridge pools that are not the host LAN."""
    try:
        network = ipaddress.ip_network(cidr, strict=False)
    except ValueError:
        return False
    if network.version != 4:
        return False
    for bridge in _CONTAINER_BRIDGE_NETWORKS:
        if network.subnet_of(bridge) or bridge.subnet_of(network) or network == bridge:
            return True
    # Wide 172.16/12 prefixes from a single eth0 are almost always Docker Compose.
    if network.subnet_of(ipaddress.ip_network("172.16.0.0/12")) and network.prefixlen <= 16:
        return True
    return False


def _normalize_candidate(cidr: str) -> str | None:
    try:
        net = ipaddress.ip_network(cidr.strip(), strict=False)
    except ValueError:
        return None
    if net.version != 4 or not is_private_subnet(str(net)):
        return None
    return str(net)


def _parse_subnet_csv(raw: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for part in (raw or "").replace(";", ",").replace("\n", ",").split(","):
        normalized = _normalize_candidate(part)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        found.append(normalized)
    return found


def _host_subnets_from_env() -> list[str]:
    return _parse_subnet_csv(os.environ.get("DITAKNET_HOST_SUBNETS", ""))


def _host_subnets_from_file() -> list[str]:
    data_dir = Path(os.environ.get("DATA_DIR") or os.environ.get("DITAKNET_DATA_DIR") or "data")
    path = data_dir / "host_subnets.json"
    if not path.is_file():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeError):
        return []
    if isinstance(payload, dict):
        raw_items = payload.get("subnets") or payload.get("cidrs") or []
    elif isinstance(payload, list):
        raw_items = payload
    else:
        return []
    found: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        normalized = _normalize_candidate(str(item))
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        found.append(normalized)
    return found


def _iface_subnets() -> tuple[set[str], set[str]]:
    lan: set[str] = set()
    container: set[str] = set()
    for iface, addrs in psutil.net_if_addrs().items():
        container_iface = _is_container_iface(iface)
        for addr in addrs:
            if addr.family != socket.AF_INET or not addr.address:
                continue
            if not is_private_ip(addr.address):
                continue
            cidr: str | None = None
            if addr.netmask:
                try:
                    iface_addr = ipaddress.ip_interface(f"{addr.address}/{addr.netmask}")
                    cidr = str(iface_addr.network)
                except ValueError:
                    cidr = None
            if not cidr:
                parts = addr.address.split(".")
                if len(parts) == 4:
                    cidr = f"{parts[0]}.{parts[1]}.{parts[2]}.0/24"
            if not cidr:
                continue
            if container_iface or is_likely_container_subnet(cidr):
                container.add(cidr)
            else:
                lan.add(cidr)
    return lan, container


def detect_local_subnets(*, include_container_networks: bool = False) -> list[str]:
    """Infer private subnets suitable for LAN monitoring setup.

    Prefers operator-provided host LAN hints and non-container interfaces.
    Docker bridge networks (for example 172.18.0.0/16) are omitted unless
    *include_container_networks* is true or no host LAN is visible.
    """
    lan: set[str] = set(_host_subnets_from_env())
    lan.update(_host_subnets_from_file())
    iface_lan, iface_container = _iface_subnets()
    lan.update(iface_lan)

    ranked_lan = sorted(lan, key=_subnet_preference_rank)
    if ranked_lan:
        return ranked_lan

    if include_container_networks or iface_container:
        return sorted(iface_container, key=_subnet_preference_rank)
    return []


def detect_container_subnets() -> list[str]:
    """Return Docker/VM bridge networks visible inside the container."""
    _lan, container = _iface_subnets()
    return sorted(container, key=_subnet_preference_rank)


def reject_container_scan_targets(subnets: list[str]) -> list[str]:
    """Normalize subnets and reject Docker/VM bridge pools as scan targets."""
    normalized = normalize_subnets(subnets)
    allowed = [cidr for cidr in normalized if not is_likely_container_subnet(cidr)]
    rejected = [cidr for cidr in normalized if is_likely_container_subnet(cidr)]
    if rejected and not allowed:
        raise ValueError(
            "Docker/container networks such as 172.18.0.0/16 cannot be scanned. "
            "Enter your real LAN CIDR (for example 192.168.10.0/24)."
        )
    return allowed


def suggest_setup_subnet(local_subnets: list[str] | None = None) -> str:
    """Pick the best subnet to pre-fill during first-run setup."""
    candidates = list(local_subnets) if local_subnets is not None else detect_local_subnets()
    if not candidates:
        return ""
    try:
        return pick_primary_subnet(candidates)
    except ValueError:
        return candidates[0]


def iter_hosts(cidr: str) -> Iterable[str]:
    """Yield host IPs in *cidr* (skips network/broadcast on typical IPv4 LANs).

    /31 and /32 include every address in the network so single-host CIDRs scan.
    """
    network = ipaddress.ip_network(cidr, strict=False)
    if network.version == 4 and network.prefixlen >= 31:
        for addr in network:
            yield str(addr)
        return
    for host in network.hosts():
        yield str(host)


def normalize_subnets(subnets: list[str]) -> list[str]:
    """Validate and deduplicate subnet list; raises ValueError if invalid."""
    normalized: list[str] = []
    seen: set[str] = set()
    for raw in subnets:
        cidr = raw.strip()
        if not cidr:
            continue
        try:
            net = ipaddress.ip_network(cidr, strict=False)
        except ValueError as exc:
            raise ValueError(f"Invalid subnet: {cidr}") from exc
        if not is_private_subnet(str(net)):
            raise ValueError(f"Only private subnets may be scanned: {cidr}")
        key = str(net)
        if key not in seen:
            seen.add(key)
            normalized.append(key)
    return normalized


def validate_scan_size(subnets: list[str], max_hosts: int) -> int:
    """Return total hosts or reject scans large enough to exhaust the server."""
    total = sum(subnet_host_count(cidr) for cidr in subnets)
    if total > max_hosts:
        raise ValueError(
            f"Discovery scan contains {total} hosts; the configured limit is "
            f"{max_hosts}. Split the network into smaller subnets."
        )
    return total


def _subnet_preference_rank(cidr: str) -> tuple[int, int]:
    """Lower rank = better default when license allows only one subnet."""
    net = ipaddress.ip_network(cidr, strict=False)
    text = str(net)
    if text.startswith("169.254."):
        return (90, net.prefixlen)
    if is_likely_container_subnet(text):
        return (80, net.prefixlen)
    if net.prefixlen < 20:
        return (60, net.prefixlen)
    if text.startswith("192.168."):
        return (0, abs(net.prefixlen - 24))
    if text.startswith("10."):
        return (10, abs(net.prefixlen - 24))
    return (20, abs(net.prefixlen - 24))


def pick_primary_subnet(subnets: list[str]) -> str:
    """Pick the most likely home/office LAN from a list of private subnets."""
    normalized = normalize_subnets(subnets)
    if not normalized:
        raise ValueError("Enter a private subnet such as 192.168.1.0/24")
    return min(normalized, key=_subnet_preference_rank)


def limit_subnets_for_scan(subnets: list[str], max_count: int | None) -> list[str]:
    """Normalize subnets and trim to the license limit, preferring typical LAN /24."""
    normalized = normalize_subnets(subnets)
    if not max_count or len(normalized) <= max_count:
        return normalized
    if max_count == 1:
        return [pick_primary_subnet(normalized)]
    ranked = sorted(normalized, key=_subnet_preference_rank)
    return ranked[:max_count]
