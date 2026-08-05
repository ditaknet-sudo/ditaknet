"""Generic HTTP / HTTPS adapter (JSON push or poll)."""

from __future__ import annotations

import asyncio
import json
from typing import Any
from urllib.parse import urlparse

from ditaknet.device_integration.adapters.base import BaseDeviceAdapter
from ditaknet.device_integration.events import NormalizedDeviceEvent
from ditaknet.device_integration.mapping import build_event, map_auth_type, map_event_type


class GenericHttpAdapter(BaseDeviceAdapter):
    key = "generic_http"
    label = "Generic HTTP"
    description = "JSON over HTTP/HTTPS push webhook or polling GET/POST."
    supported_transports = ("http", "https")
    supported_modes = ("push", "polling")

    def parse_payload(
        self,
        device: dict[str, Any],
        payload: Any,
        *,
        source_ip: str = "",
    ) -> list[NormalizedDeviceEvent]:
        data = payload
        if isinstance(payload, (bytes, bytearray)):
            try:
                data = json.loads(payload.decode("utf-8", errors="ignore"))
            except json.JSONDecodeError:
                data = {"raw": payload.decode("utf-8", errors="ignore")}
        elif isinstance(payload, str):
            try:
                data = json.loads(payload)
            except json.JSONDecodeError:
                data = {"raw": payload}

        rows: list[Any]
        if isinstance(data, list):
            rows = data
        elif isinstance(data, dict):
            for key in ("events", "records", "data", "items"):
                if isinstance(data.get(key), list):
                    rows = data[key]
                    break
            else:
                rows = [data]
        else:
            rows = [{"raw": data}]

        events: list[NormalizedDeviceEvent] = []
        for row in rows:
            if not isinstance(row, dict):
                row = {"value": row}
            emp = (
                row.get("employee_external_id")
                or row.get("employee_id")
                or row.get("user_id")
                or row.get("pin")
                or row.get("uid")
                or ""
            )
            ev = row.get("event_type") or row.get("type") or row.get("status") or ""
            auth = row.get("authentication_type") or row.get("verify_type") or row.get("auth") or ""
            when = row.get("event_time_device") or row.get("time") or row.get("timestamp") or ""
            events.append(
                build_event(
                    device,
                    employee_external_id=str(emp),
                    event_type=map_event_type(device, ev) if ev != "" else "unknown",
                    authentication_type=map_auth_type(device, auth) if auth != "" else "unknown",
                    event_time_device=str(when),
                    raw_payload={"source_ip": source_ip, "row": row},
                )
            )
        return events

    async def test_connection(self, device: dict[str, Any]) -> dict[str, Any]:
        host = str(device.get("host") or "").strip()
        if not host:
            return {"ok": False, "message": "Host / domain is required"}
        transport = str(device.get("transport") or "http").lower()
        port = int(device.get("listen_port") or (443 if transport == "https" else 80))
        url = host if "://" in host else f"{transport}://{host}:{port}/"
        parsed = urlparse(url)
        target = parsed.hostname or host
        timeout = float(device.get("connection_timeout_seconds") or 5)
        try:
            reader, writer = await asyncio.wait_for(asyncio.open_connection(target, port), timeout=timeout)
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
            del reader
            return {"ok": True, "message": f"TCP connect to {target}:{port} succeeded"}
        except Exception as exc:
            return {"ok": False, "message": f"Connect failed: {exc}"}

    async def poll(self, device: dict[str, Any]) -> list[NormalizedDeviceEvent]:
        # Outbound HTTP poll requires httpx; keep soft dependency.
        try:
            import httpx
        except Exception:
            return []
        host = str(device.get("host") or "").strip()
        if not host:
            return []
        transport = str(device.get("transport") or "http").lower()
        port = int(device.get("listen_port") or (443 if transport == "https" else 80))
        url = host if "://" in host else f"{transport}://{host}:{port}/events"
        headers = {}
        secret = str(device.get("auth_secret") or "")
        if secret:
            headers["Authorization"] = f"Bearer {secret}"
            headers["X-API-Key"] = secret
        timeout = float(device.get("connection_timeout_seconds") or 5)
        async with httpx.AsyncClient(timeout=timeout, verify=False) as client:
            response = await client.get(url, headers=headers)
            response.raise_for_status()
            return self.parse_payload(device, response.json())
