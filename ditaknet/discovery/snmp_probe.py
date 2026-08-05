"""Optional SNMP discovery for managed devices (no community guessing)."""

from __future__ import annotations

from typing import Any

from ditaknet import database as db


async def snmp_configured() -> bool:
    community = (await db.get_app_setting("discovery_snmp_community", "") or "").strip()
    return bool(community)


async def snmp_status() -> dict[str, Any]:
    if not await snmp_configured():
        return {
            "configured": False,
            "message": "SNMP not configured",
            "sysName": "",
            "sysDescr": "",
            "sysObjectID": "",
            "interfaces": [],
            "lldp_neighbors": [],
        }
    return {
        "configured": True,
        "message": "SNMP community configured",
    }


async def probe_snmp(ip: str, *, timeout: float = 2.0) -> dict[str, Any]:
    """Best-effort SNMP GET for sysName/sysDescr when community is configured."""
    community = (await db.get_app_setting("discovery_snmp_community", "") or "").strip()
    if not community:
        return {
            "configured": False,
            "message": "SNMP not configured",
            "sysName": "",
            "sysDescr": "",
            "sysObjectID": "",
            "interfaces": [],
            "lldp_neighbors": [],
        }
    try:
        from pysnmp.hlapi.asyncio import (  # type: ignore
            CommunityData,
            ContextData,
            ObjectIdentity,
            ObjectType,
            SnmpEngine,
            UdpTransportTarget,
            getCmd,
        )
    except Exception:
        return {
            "configured": True,
            "message": "SNMP library not installed",
            "sysName": "",
            "sysDescr": "",
            "sysObjectID": "",
            "interfaces": [],
            "lldp_neighbors": [],
        }

    oids = [
        ObjectType(ObjectIdentity("1.3.6.1.2.1.1.5.0")),  # sysName
        ObjectType(ObjectIdentity("1.3.6.1.2.1.1.1.0")),  # sysDescr
        ObjectType(ObjectIdentity("1.3.6.1.2.1.1.2.0")),  # sysObjectID
    ]
    try:
        error_indication, error_status, _error_index, var_binds = await getCmd(
            SnmpEngine(),
            CommunityData(community, mpModel=1),
            UdpTransportTarget((ip, 161), timeout=timeout, retries=0),
            ContextData(),
            *oids,
        )
    except Exception as exc:
        return {
            "configured": True,
            "message": f"SNMP probe failed: {exc}",
            "sysName": "",
            "sysDescr": "",
            "sysObjectID": "",
            "interfaces": [],
            "lldp_neighbors": [],
        }
    if error_indication or error_status:
        return {
            "configured": True,
            "message": str(error_indication or error_status),
            "sysName": "",
            "sysDescr": "",
            "sysObjectID": "",
            "interfaces": [],
            "lldp_neighbors": [],
        }
    values = [str(val) for _oid, val in var_binds]
    while len(values) < 3:
        values.append("")
    return {
        "configured": True,
        "message": "ok",
        "sysName": values[0][:200],
        "sysDescr": values[1][:500],
        "sysObjectID": values[2][:200],
        "interfaces": [],
        "lldp_neighbors": [],
    }
