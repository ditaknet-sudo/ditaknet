"""Raw packet / payload capture adapter (stores opaque payloads as events)."""

from __future__ import annotations

from typing import Any

from ditaknet.device_integration.adapters.base import BaseDeviceAdapter
from ditaknet.device_integration.events import NormalizedDeviceEvent
from ditaknet.device_integration.mapping import build_event


class RawCaptureAdapter(BaseDeviceAdapter):
    key = "raw_capture"
    label = "Raw Capture"
    description = "Store raw packets/payloads without vendor parsing (diagnostics)."
    supported_transports = ("http", "https", "tcp", "udp")
    supported_modes = ("push",)

    def parse_payload(
        self,
        device: dict[str, Any],
        payload: Any,
        *,
        source_ip: str = "",
    ) -> list[NormalizedDeviceEvent]:
        if isinstance(payload, (bytes, bytearray)):
            raw = {
                "hex": payload.hex(),
                "text": payload.decode("utf-8", errors="replace"),
                "length": len(payload),
            }
        else:
            raw = {"payload": payload}
        raw["source_ip"] = source_ip
        return [
            build_event(
                device,
                employee_external_id="",
                event_type="unknown",
                authentication_type="unknown",
                event_time_device="",
                raw_payload=raw,
            )
        ]

    async def test_connection(self, device: dict[str, Any]) -> dict[str, Any]:
        enabled = bool(int(device.get("raw_packet_capture") or 0))
        return {
            "ok": True,
            "message": "Raw capture ready" if enabled else "Enable Raw packet capture on the device settings",
        }
