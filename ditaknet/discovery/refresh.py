"""Scheduled discovery refresh for monitored subnets."""

from __future__ import annotations

import json
from typing import Any

from loguru import logger

from ditaknet import database as db
from ditaknet.config import settings
from ditaknet.core.licensing import license_service
from ditaknet.discovery.scheduler import discovery_scheduler
from ditaknet.discovery.subnet import reject_container_scan_targets

REFRESH_INTERVAL_SETTING = "discovery_refresh_interval_minutes"


async def refresh_interval_minutes() -> int:
    stored = await db.get_app_setting(REFRESH_INTERVAL_SETTING)
    if stored:
        try:
            return max(1, int(stored))
        except ValueError:
            pass
    return max(1, int(settings.discovery_refresh_interval_minutes))


async def ensure_refresh_defaults() -> None:
    """Do not auto-register subnets; admin must configure monitored networks."""
    return


async def register_monitored_subnet(subnet: str, *, vlan_id: str = "", name: str = "") -> None:
    from ditaknet.discovery import store as discovery_store
    from ditaknet.discovery.subnet import reject_container_scan_targets

    normalized = reject_container_scan_targets([subnet.strip()])
    if not normalized:
        return
    cidr = normalized[0]
    existing = await discovery_store.list_monitored_networks(enabled_only=False)
    for net in existing:
        if str(net.get("cidr") or "") == cidr:
            updates: dict[str, Any] = {}
            if vlan_id.strip() and not str(net.get("vlan_id") or "").strip():
                updates["vlan_id"] = vlan_id.strip()
            if updates:
                await discovery_store.update_monitored_network(int(net["id"]), **updates)
            return
    await discovery_store.create_monitored_network(
        name=(name or f"Network {cidr}").strip() or f"Network {cidr}",
        cidr=cidr,
        vlan_id=vlan_id.strip(),
        description="Configured during setup",
        scan_mode="quick",
        enabled=True,
        auto_refresh_enabled=True,
    )

async def run_discovery_refresh() -> dict[str, Any]:
    """Start a refresh scan when monitored networks are configured."""
    from ditaknet.discovery import store as discovery_store
    from ditaknet.discovery.networks_service import scannable_monitored_networks

    nets = await scannable_monitored_networks()
    subnets = [
        str(n.get("cidr") or "")
        for n in nets
        if n.get("cidr") and n.get("auto_refresh_enabled")
    ]
    if not subnets:
        subnets = await discovery_store.list_discovery_monitored_subnets()
    if not subnets:
        return {"started": False, "reason": "no_subnets"}
    try:
        subnets = reject_container_scan_targets(subnets)
    except ValueError as exc:
        logger.warning("Discovery refresh skipped container networks: {}", exc)
        return {"started": False, "reason": "container_network"}
    if not subnets:
        return {"started": False, "reason": "no_subnets"}

    scans = await db.list_discovery_scans(limit=5)
    if any(scan.get("status") in {"pending", "running"} for scan in scans):
        return {"started": False, "reason": "scan_already_running"}

    try:
        await license_service.enforce_discovery_scan(subnets)
    except Exception as exc:
        logger.debug("Discovery refresh skipped: {}", exc)
        return {"started": False, "reason": type(exc).__name__}

    profile = str(settings.discovery_refresh_scan_mode or "quick").lower()
    if profile not in {"quick", "normal", "deep"}:
        profile = "quick"

    scan = await db.create_discovery_scan(profile, json.dumps(subnets))
    scan_id = int(scan["id"])
    await discovery_scheduler.start_scan(scan_id, subnets, profile)
    await discovery_store.set_last_discovery_refresh_at()

    try:
        from ditaknet.core.system_log_service import record

        await record(
            "info",
            "discovery",
            "scan_started",
            f"Scheduled discovery refresh started for {subnets[0]}",
            source="discovery_refresh",
            entity_type="scan",
            entity_id=scan_id,
        )
    except Exception:
        pass

    return {"started": True, "scan_id": scan_id, "subnets": subnets}
