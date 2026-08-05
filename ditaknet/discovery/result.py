"""Structured discovery result helpers (API/UI contract)."""

from __future__ import annotations

from typing import Any

from ditaknet.discovery.diagnostics import running_in_container
from ditaknet.discovery.oui import format_mac, lookup_vendor


def mac_status_for(mac: str | None, *, sources: list[str] | None = None) -> str | None:
    if format_mac(mac):
        return None
    sources = sources or []
    if running_in_container() and "arp" not in sources and "mikrotik_arp" not in sources:
        return "not_visible_from_current_network"
    return "not_discovered"


def docker_mac_diagnostics() -> list[str]:
    if not running_in_container():
        return []
    return [
        "Scanner is running inside Docker bridge network",
        "MAC discovery requires same Layer 2 network, host networking/macvlan, or router ARP table integration",
    ]


def structured_device_result(device: dict[str, Any] | Any) -> dict[str, Any]:
    """Normalize a discovered host/inventory row into the deep-discovery API shape."""
    if hasattr(device, "__dict__") and not isinstance(device, dict):
        raw = {
            "ip_address": getattr(device, "ip_address", ""),
            "mac_address": getattr(device, "mac_address", ""),
            "vendor": getattr(device, "vendor", ""),
            "hostname": getattr(device, "hostname", ""),
            "detected_type": getattr(device, "detected_type", "unknown"),
            "confidence": getattr(device, "confidence", 0),
            "discovery_source": getattr(device, "discovery_source", ""),
            "open_ports": getattr(device, "open_ports", []),
            "raw_metadata": getattr(device, "raw_metadata", {}),
            "last_seen_at": getattr(device, "last_seen_at", None),
            "device_state": getattr(device, "device_state", ""),
        }
    else:
        raw = dict(device)

    metadata = raw.get("raw_metadata") or {}
    if isinstance(metadata, str):
        try:
            import json

            metadata = json.loads(metadata)
        except Exception:
            metadata = {}
    if not isinstance(metadata, dict):
        metadata = {}

    mac = format_mac(raw.get("mac_address") or metadata.get("mac_address") or "")
    vendor = str(raw.get("vendor") or metadata.get("vendor") or "")
    if mac and not vendor:
        vendor = lookup_vendor(mac)

    sources: list[str] = []
    for key in ("sources", "discovery_sources"):
        value = metadata.get(key) or raw.get(key)
        if isinstance(value, list):
            sources.extend(str(item) for item in value if item)
    source = str(raw.get("discovery_source") or metadata.get("discovery_source") or "")
    if source:
        sources.append(source)
    for hint, label in (
        ("dhcp_hostname", "dhcp"),
        ("netbios_name", "netbios"),
        ("dns_name", "dns"),
        ("mdns_name", "mdns"),
        ("mikrotik_arp", "mikrotik_arp"),
        ("snmp_descr", "snmp"),
    ):
        if metadata.get(hint):
            sources.append(label)
    if mac:
        sources.append("arp")
    # unique preserve order
    seen: set[str] = set()
    unique_sources: list[str] = []
    for item in sources:
        if item and item not in seen:
            seen.add(item)
            unique_sources.append(item)

    reasons = metadata.get("evidence") or metadata.get("reasons") or []
    if not isinstance(reasons, list):
        reasons = []

    open_ports = raw.get("open_ports") or metadata.get("open_ports") or []
    if isinstance(open_ports, str):
        try:
            import json

            open_ports = json.loads(open_ports)
        except Exception:
            open_ports = []
    if not isinstance(open_ports, list):
        open_ports = []

    result: dict[str, Any] = {
        "ip": str(raw.get("ip_address") or raw.get("ip") or ""),
        "mac": mac or None,
        "vendor": vendor or None,
        "hostname": str(raw.get("hostname") or metadata.get("hostname") or "") or None,
        "device_type": str(raw.get("detected_type") or raw.get("device_type") or "unknown"),
        "confidence": int(raw.get("confidence") or 0),
        "sources": unique_sources,
        "open_ports": [int(p) for p in open_ports if str(p).isdigit() or isinstance(p, int)],
        "reasons": [str(r) for r in reasons],
        "status": str(raw.get("device_state") or raw.get("status") or "seen"),
        "last_seen": raw.get("last_seen_at") or raw.get("last_seen"),
    }
    status = mac_status_for(mac, sources=unique_sources)
    if status:
        result["mac_status"] = status
        result["diagnostics"] = docker_mac_diagnostics() if status == "not_visible_from_current_network" else [
            "MAC address was not discovered from available ARP/DHCP/router sources"
        ]
    return result
