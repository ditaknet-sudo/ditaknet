"""Custom protocol adapter — user-defined JSON field mapping."""

from __future__ import annotations

import json
from typing import Any

from ditaknet.device_integration.adapters.base import BaseDeviceAdapter
from ditaknet.device_integration.events import NormalizedDeviceEvent
from ditaknet.device_integration.mapping import build_event, map_auth_type, map_event_type, parse_json_map


class CustomProtocolAdapter(BaseDeviceAdapter):
    key = "custom_protocol"
    label = "Custom Protocol"
    description = "Map arbitrary JSON fields via employee/event/auth mapping tables."
    supported_transports = ("http", "https", "tcp", "udp")
    supported_modes = ("push", "polling")

    def parse_payload(
        self,
        device: dict[str, Any],
        payload: Any,
        *,
        source_ip: str = "",
    ) -> list[NormalizedDeviceEvent]:
        if isinstance(payload, (bytes, bytearray, str)):
            try:
                data = json.loads(payload if isinstance(payload, str) else payload.decode("utf-8", errors="ignore"))
            except json.JSONDecodeError:
                data = {"raw": payload if isinstance(payload, str) else payload.decode("utf-8", errors="ignore")}
        else:
            data = payload
        rows = data if isinstance(data, list) else [data if isinstance(data, dict) else {"raw": data}]
        field_map = parse_json_map(device.get("custom_field_mapping_json"))
        emp_key = str(field_map.get("employee") or "employee_id")
        event_key = str(field_map.get("event") or "event_type")
        auth_key = str(field_map.get("auth") or "authentication_type")
        time_key = str(field_map.get("time") or "event_time")
        events: list[NormalizedDeviceEvent] = []
        for row in rows:
            if not isinstance(row, dict):
                row = {"value": row}
            events.append(
                build_event(
                    device,
                    employee_external_id=str(row.get(emp_key) or ""),
                    event_type=map_event_type(device, row.get(event_key)),
                    authentication_type=map_auth_type(device, row.get(auth_key)),
                    event_time_device=str(row.get(time_key) or ""),
                    raw_payload={"source_ip": source_ip, "row": row},
                )
            )
        return events

    async def test_connection(self, device: dict[str, Any]) -> dict[str, Any]:
        return {
            "ok": True,
            "message": "Custom protocol adapter is configured. Use push endpoint or polling with field mappings.",
        }
