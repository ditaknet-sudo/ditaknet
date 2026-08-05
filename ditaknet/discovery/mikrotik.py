"""Optional MikroTik RouterOS integration for ARP/DHCP enrichment."""

from __future__ import annotations

from typing import Any

from loguru import logger

from ditaknet.discovery.dhcp_leases import DhcpLease


async def _mikrotik_settings() -> dict[str, str]:
    from ditaknet import database as db

    return {
        "host": (await db.get_app_setting("mikrotik_host", "") or "").strip(),
        "user": (await db.get_app_setting("mikrotik_user", "") or "").strip(),
        "password": (await db.get_app_setting("mikrotik_password", "") or "").strip(),
        "port": (await db.get_app_setting("mikrotik_api_port", "8728") or "8728").strip(),
        "use_ssl": (await db.get_app_setting("mikrotik_api_ssl", "0") or "0").strip(),
    }


def mikrotik_configured(settings: dict[str, str] | None = None) -> bool:
    cfg = settings or {}
    return bool(cfg.get("host") and cfg.get("user") and cfg.get("password"))


async def fetch_mikrotik_dhcp_leases() -> list[DhcpLease]:
    """Fetch DHCP leases via RouterOS API when configured; otherwise empty."""
    cfg = await _mikrotik_settings()
    if not mikrotik_configured(cfg):
        return []
    try:
        # Optional dependency — only used when settings exist.
        from routeros_api import RouterOsApiPool  # type: ignore
    except Exception:
        logger.info("MikroTik integration skipped: routeros_api package not installed")
        return []
    try:
        pool = RouterOsApiPool(
            cfg["host"],
            username=cfg["user"],
            password=cfg["password"],
            port=int(cfg["port"] or 8728),
            use_ssl=cfg.get("use_ssl") in {"1", "true", "yes"},
            plaintext_login=True,
        )
        api = pool.get_api()
        rows = api.get_resource("/ip/dhcp-server/lease").get()
        leases: list[DhcpLease] = []
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            ip = str(row.get("address") or "").strip()
            mac = str(row.get("mac-address") or "").strip().upper()
            if not ip:
                continue
            leases.append(
                DhcpLease(
                    ip=ip,
                    mac=mac,
                    hostname=str(row.get("host-name") or row.get("comment") or "").strip(),
                    lease_time=str(row.get("expires-after") or ""),
                    source="mikrotik_dhcp",
                    comment=str(row.get("comment") or ""),
                    interface=str(row.get("server") or ""),
                    active=str(row.get("status") or "").lower() == "bound",
                    raw={k: v for k, v in row.items() if k not in {"password"}},
                )
            )
        pool.disconnect()
        return leases
    except Exception as exc:
        logger.warning("MikroTik DHCP lease fetch failed: {}", exc)
        return []


async def fetch_mikrotik_arp() -> list[dict[str, Any]]:
    """Fetch IP/MAC pairs from MikroTik ARP table when configured."""
    cfg = await _mikrotik_settings()
    if not mikrotik_configured(cfg):
        return []
    try:
        from routeros_api import RouterOsApiPool  # type: ignore
    except Exception:
        return []
    try:
        pool = RouterOsApiPool(
            cfg["host"],
            username=cfg["user"],
            password=cfg["password"],
            port=int(cfg["port"] or 8728),
            use_ssl=cfg.get("use_ssl") in {"1", "true", "yes"},
            plaintext_login=True,
        )
        api = pool.get_api()
        rows = api.get_resource("/ip/arp").get()
        result: list[dict[str, Any]] = []
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            ip = str(row.get("address") or "").strip()
            mac = str(row.get("mac-address") or "").strip().upper()
            if not ip or not mac:
                continue
            result.append(
                {
                    "ip": ip,
                    "mac": mac,
                    "interface": str(row.get("interface") or ""),
                    "comment": str(row.get("comment") or ""),
                    "source": "mikrotik_arp",
                }
            )
        pool.disconnect()
        return result
    except Exception as exc:
        logger.warning("MikroTik ARP fetch failed: {}", exc)
        return []


def mikrotik_status() -> dict[str, Any]:
    return {
        "integration": "mikrotik",
        "mandatory": False,
        "status": "optional",
        "message": "Configure mikrotik_host/user/password in app settings to enable router ARP/DHCP import.",
    }
