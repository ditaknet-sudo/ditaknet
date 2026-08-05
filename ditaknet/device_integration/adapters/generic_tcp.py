"""Generic TCP line/JSON adapter."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from ditaknet.device_integration.adapters.base import BaseDeviceAdapter
from ditaknet.device_integration.events import NormalizedDeviceEvent
from ditaknet.device_integration.mapping import build_event, map_auth_type, map_event_type


class GenericTcpAdapter(BaseDeviceAdapter):
    key = "generic_tcp"
    label = "Generic TCP"
    description = "Line-delimited JSON or key=value pairs over TCP."
    supported_transports = ("tcp",)
    supported_modes = ("push", "polling")

    def parse_payload(
        self,
        device: dict[str, Any],
        payload: Any,
        *,
        source_ip: str = "",
    ) -> list[NormalizedDeviceEvent]:
        text = payload.decode("utf-8", errors="ignore") if isinstance(payload, (bytes, bytearray)) else str(payload or "")
        events: list[NormalizedDeviceEvent] = []
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            row: dict[str, Any]
            try:
                parsed = json.loads(line)
                row = parsed if isinstance(parsed, dict) else {"value": parsed}
            except json.JSONDecodeError:
                row = {}
                for part in line.replace(";", ",").split(","):
                    if "=" in part:
                        k, v = part.split("=", 1)
                        row[k.strip()] = v.strip()
                if not row:
                    row = {"raw": line}
            emp = row.get("employee_id") or row.get("pin") or row.get("uid") or row.get("user") or ""
            events.append(
                build_event(
                    device,
                    employee_external_id=str(emp),
                    event_type=map_event_type(device, row.get("event") or row.get("status") or ""),
                    authentication_type=map_auth_type(device, row.get("auth") or row.get("verify") or ""),
                    event_time_device=str(row.get("time") or ""),
                    raw_payload={"source_ip": source_ip, "line": line, "row": row},
                )
            )
        return events

    async def test_connection(self, device: dict[str, Any]) -> dict[str, Any]:
        host = str(device.get("host") or "").strip()
        port = int(device.get("listen_port") or 0)
        if not host or not port:
            return {"ok": False, "message": "Host and TCP port are required"}
        timeout = float(device.get("connection_timeout_seconds") or 5)
        try:
            _reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=timeout)
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
            return {"ok": True, "message": f"TCP connect to {host}:{port} succeeded"}
        except Exception as exc:
            return {"ok": False, "message": f"TCP connect failed: {exc}"}
