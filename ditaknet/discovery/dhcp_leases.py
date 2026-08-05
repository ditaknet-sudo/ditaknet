"""DHCP lease import structures and optional MikroTik lease source."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any


@dataclass
class DhcpLease:
    ip: str
    mac: str = ""
    hostname: str = ""
    lease_time: str = ""
    source: str = "dhcp"
    comment: str = ""
    interface: str = ""
    active: bool = True
    raw: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        return payload


def _now() -> str:
    return datetime.now(UTC).isoformat()


def leases_to_ip_index(leases: list[DhcpLease]) -> dict[str, DhcpLease]:
    return {lease.ip: lease for lease in leases if lease.ip}


async def load_dhcp_leases_from_settings() -> list[DhcpLease]:
    """Load optional DHCP leases from app settings / MikroTik when configured."""
    from ditaknet import database as db

    source = (await db.get_app_setting("discovery_dhcp_source", "") or "").strip().lower()
    if source == "mikrotik":
        from ditaknet.discovery.mikrotik import fetch_mikrotik_dhcp_leases

        return await fetch_mikrotik_dhcp_leases()
    # JSON blob stored in settings for manual/imported leases.
    raw = await db.get_app_setting("discovery_dhcp_leases_json", "[]") or "[]"
    try:
        import json

        items = json.loads(raw)
    except Exception:
        return []
    leases: list[DhcpLease] = []
    if not isinstance(items, list):
        return []
    for item in items:
        if not isinstance(item, dict) or not item.get("ip"):
            continue
        leases.append(
            DhcpLease(
                ip=str(item.get("ip") or "").strip(),
                mac=str(item.get("mac") or "").strip().upper().replace("-", ":"),
                hostname=str(item.get("hostname") or "").strip(),
                lease_time=str(item.get("lease_time") or item.get("expires") or ""),
                source=str(item.get("source") or "dhcp_import"),
                comment=str(item.get("comment") or ""),
                interface=str(item.get("interface") or ""),
                active=bool(item.get("active", True)),
                raw=item,
            )
        )
    return leases


def dhcp_status_message() -> str:
    return "DHCP lease source not configured"
