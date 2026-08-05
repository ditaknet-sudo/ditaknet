"""Ingest normalized events from any adapter."""

from __future__ import annotations

import json
from typing import Any

from loguru import logger

from ditaknet.device_integration import store
from ditaknet.device_integration.events import NormalizedDeviceEvent
from ditaknet.device_integration.mapping import ip_allowed
from ditaknet.device_integration.registry import adapter_registry


class DeviceIntegrationError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


async def ingest_raw(
    device: dict[str, Any],
    payload: Any,
    *,
    source_ip: str = "",
    require_enabled: bool = True,
) -> list[dict[str, Any]]:
    if require_enabled and not int(device.get("enabled") or 0):
        raise DeviceIntegrationError("disabled", "Device is disabled")
    if not ip_allowed(device, source_ip):
        await store.add_log(int(device["id"]), "warning", f"Rejected source IP {source_ip}", detail_json={"source_ip": source_ip})
        raise DeviceIntegrationError("ip_blocked", "Source IP is not in whitelist")

    adapter = adapter_registry.get(str(device.get("adapter_key") or ""))
    if adapter is None:
        raise DeviceIntegrationError("unknown_adapter", f"Adapter not found: {device.get('adapter_key')}")

    # Raw capture override: also store opaque payload when enabled.
    events = adapter.parse_payload(device, payload, source_ip=source_ip)
    if int(device.get("raw_packet_capture") or 0) and adapter.key != "raw_capture":
        raw_adapter = adapter_registry.get("raw_capture")
        if raw_adapter is not None:
            events = list(events) + raw_adapter.parse_payload(device, payload, source_ip=source_ip)

    saved: list[dict[str, Any]] = []
    preview = ""
    try:
        preview = json.dumps(payload if not isinstance(payload, (bytes, bytearray)) else {"bytes": len(payload)})[:500]
    except Exception:
        preview = str(payload)[:500]

    for event in events:
        if isinstance(event, NormalizedDeviceEvent):
            data = event.to_dict()
        else:
            data = dict(event)
        event_id = await store.insert_event(int(device["id"]), data)
        data["id"] = event_id
        saved.append(data)

    await store.touch_connection(
        int(device["id"]),
        status="online",
        last_received_data=preview,
        error="",
    )
    await store.add_log(
        int(device["id"]),
        "info",
        f"Ingested {len(saved)} event(s) via {adapter.key}",
        detail_json={"count": len(saved), "source_ip": source_ip},
    )
    logger.info(
        "Device integration device_id={} adapter={} events={}",
        device.get("id"),
        adapter.key,
        len(saved),
    )
    return saved


async def test_device_connection(device: dict[str, Any]) -> dict[str, Any]:
    adapter = adapter_registry.get(str(device.get("adapter_key") or ""))
    if adapter is None:
        result = {"ok": False, "message": f"Unknown adapter: {device.get('adapter_key')}"}
    else:
        try:
            result = await adapter.test_connection(device)
        except Exception as exc:
            result = {"ok": False, "message": str(exc)}
    status = "online" if result.get("ok") else "error"
    await store.touch_connection(
        int(device["id"]),
        status=status,
        last_received_data=str(result.get("message") or "")[:500],
        error="" if result.get("ok") else str(result.get("message") or ""),
    )
    await store.add_log(
        int(device["id"]),
        "info" if result.get("ok") else "error",
        f"Test connection: {result.get('message')}",
        detail_json=result,
    )
    return result
