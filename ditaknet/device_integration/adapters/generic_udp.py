"""Generic UDP datagram adapter."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from ditaknet.device_integration.adapters.base import BaseDeviceAdapter
from ditaknet.device_integration.events import NormalizedDeviceEvent
from ditaknet.device_integration.mapping import build_event, map_auth_type, map_event_type


class GenericUdpAdapter(BaseDeviceAdapter):
    key = "generic_udp"
    label = "Generic UDP"
    description = "JSON or key=value datagrams over UDP."
    supported_transports = ("udp",)
    supported_modes = ("push",)

    def parse_payload(
        self,
        device: dict[str, Any],
        payload: Any,
        *,
        source_ip: str = "",
    ) -> list[NormalizedDeviceEvent]:
        text = payload.decode("utf-8", errors="ignore") if isinstance(payload, (bytes, bytearray)) else str(payload or "")
        try:
            data = json.loads(text)
            row = data if isinstance(data, dict) else {"value": data}
        except json.JSONDecodeError:
            row = {"raw": text}
        emp = row.get("employee_id") or row.get("pin") or row.get("uid") or ""
        return [
            build_event(
                device,
                employee_external_id=str(emp),
                event_type=map_event_type(device, row.get("event") or row.get("status") or ""),
                authentication_type=map_auth_type(device, row.get("auth") or ""),
                event_time_device=str(row.get("time") or ""),
                raw_payload={"source_ip": source_ip, "row": row},
            )
        ]

    async def test_connection(self, device: dict[str, Any]) -> dict[str, Any]:
        host = str(device.get("host") or "").strip()
        port = int(device.get("listen_port") or 0)
        if not host or not port:
            return {"ok": False, "message": "Host and UDP port are required"}
        try:
            loop = asyncio.get_running_loop()
            transport, _protocol = await loop.create_datagram_endpoint(
                asyncio.DatagramProtocol,
                remote_addr=(host, port),
            )
            transport.sendto(b"ditaknet-ping")
            transport.close()
            return {"ok": True, "message": f"UDP datagram sent to {host}:{port}"}
        except Exception as exc:
            return {"ok": False, "message": f"UDP test failed: {exc}"}
