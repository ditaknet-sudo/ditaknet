"""Build discovery identity payload for device/host detail pages."""

from __future__ import annotations

import json
from typing import Any

from ditaknet.discovery.oui import format_mac, lookup_vendor
from ditaknet.discovery.result import structured_device_result
from ditaknet.discovery.snmp_probe import snmp_status


def _parse_meta(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        parsed = json.loads(str(raw))
    except (TypeError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


async def build_host_discovery_context(host: dict[str, Any]) -> dict[str, Any]:
    """Return structured discovery fields for a monitored host (real data only)."""
    meta = _parse_meta(host.get("discovery_metadata_json"))
    mac = format_mac(host.get("mac_address") or meta.get("mac_address") or "")
    vendor = str(host.get("vendor") or meta.get("vendor") or "")
    if mac and not vendor:
        vendor = lookup_vendor(mac)

    payload = structured_device_result(
        {
            "ip_address": host.get("address") or host.get("last_ip") or "",
            "mac_address": mac,
            "hostname": host.get("hostname") or meta.get("hostname") or "",
            "vendor": vendor,
            "detected_type": host.get("host_type") or meta.get("detected_type") or "unknown",
            "confidence": meta.get("confidence") or 0,
            "discovery_source": meta.get("discovery_source") or "",
            "open_ports": meta.get("open_ports") or [],
            "raw_metadata": meta,
            "device_state": "imported",
            "last_seen_at": host.get("updated_at"),
        }
    )

    hostname_sources = []
    for key, label in (
        ("dns_name", "dns"),
        ("mdns_name", "mdns"),
        ("netbios_name", "netbios"),
        ("dhcp_hostname", "dhcp"),
    ):
        if meta.get(key):
            hostname_sources.append(label)
    payload["hostname_sources"] = hostname_sources
    payload["snmp"] = await snmp_status()
    if isinstance(meta.get("snmp"), dict):
        payload["snmp"] = meta["snmp"]
    return payload
