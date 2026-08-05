"""ZKTeco Push (ADMS / iclock-style) adapter foundation."""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs

from ditaknet.device_integration.adapters.base import BaseDeviceAdapter
from ditaknet.device_integration.events import NormalizedDeviceEvent
from ditaknet.device_integration.mapping import build_event, map_auth_type, map_event_type


class ZktecoPushAdapter(BaseDeviceAdapter):
    key = "zkteco_push"
    label = "ZKTeco Push"
    description = "ZKTeco ADMS/Push attendance records (ATTLOG / JSON)."
    supported_transports = ("http", "https")
    supported_modes = ("push",)

    def parse_payload(
        self,
        device: dict[str, Any],
        payload: Any,
        *,
        source_ip: str = "",
    ) -> list[NormalizedDeviceEvent]:
        text = ""
        if isinstance(payload, (bytes, bytearray)):
            text = payload.decode("utf-8", errors="ignore")
        elif isinstance(payload, dict):
            return self._from_dict_rows(device, [payload], source_ip=source_ip)
        else:
            text = str(payload or "")

        # Query-string style body
        if "=" in text and "\t" not in text and "\n" not in text[:80]:
            qs = {k: v[0] if v else "" for k, v in parse_qs(text).items()}
            if qs:
                return self._from_dict_rows(device, [qs], source_ip=source_ip)

        events: list[NormalizedDeviceEvent] = []
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("OPLOG"):
                continue
            # ATTLOG: pin\ttime\tstatus\tverify\t...
            parts = line.split("\t") if "\t" in line else line.split(",")
            if len(parts) < 2:
                continue
            pin = parts[0].strip()
            when = parts[1].strip() if len(parts) > 1 else ""
            status = parts[2].strip() if len(parts) > 2 else "0"
            verify = parts[3].strip() if len(parts) > 3 else ""
            events.append(
                build_event(
                    device,
                    employee_external_id=pin,
                    event_type=map_event_type(device, status),
                    authentication_type=map_auth_type(device, verify),
                    event_time_device=when,
                    raw_payload={"source_ip": source_ip, "attlog": parts},
                )
            )
        return events

    def _from_dict_rows(
        self,
        device: dict[str, Any],
        rows: list[dict[str, Any]],
        *,
        source_ip: str,
    ) -> list[NormalizedDeviceEvent]:
        events: list[NormalizedDeviceEvent] = []
        for row in rows:
            pin = row.get("pin") or row.get("Pin") or row.get("user_id") or row.get("employee_id") or ""
            when = row.get("time") or row.get("DateTime") or row.get("timestamp") or ""
            status = row.get("status") or row.get("State") or row.get("event") or "0"
            verify = row.get("verify") or row.get("VerifyType") or row.get("auth") or ""
            events.append(
                build_event(
                    device,
                    employee_external_id=str(pin),
                    event_type=map_event_type(device, status),
                    authentication_type=map_auth_type(device, verify),
                    event_time_device=str(when),
                    raw_payload={"source_ip": source_ip, "row": row},
                )
            )
        return events

    async def test_connection(self, device: dict[str, Any]) -> dict[str, Any]:
        if not str(device.get("external_device_id") or "").strip():
            return {"ok": False, "message": "Device ID is required for ZKTeco Push"}
        if not str(device.get("auth_secret") or "").strip():
            return {"ok": False, "message": "Device password / API key is recommended for ZKTeco Push"}
        return {
            "ok": True,
            "message": "ZKTeco Push endpoint is ready. Point device ADMS/Push URL to DitakNet push path.",
        }
