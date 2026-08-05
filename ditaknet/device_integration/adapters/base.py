"""Base adapter interface for Device Integration Server."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from ditaknet.device_integration.events import NormalizedDeviceEvent


class BaseDeviceAdapter(ABC):
    """Manufacturer / protocol adapter.

    New vendors: subclass, register via ``adapter_registry.register(...)``,
    no core changes required.
    """

    key: str = "base"
    label: str = "Base"
    description: str = ""
    supported_transports: tuple[str, ...] = ("http", "https", "tcp", "udp")
    supported_modes: tuple[str, ...] = ("push", "polling")

    @abstractmethod
    def parse_payload(
        self,
        device: dict[str, Any],
        payload: Any,
        *,
        source_ip: str = "",
    ) -> list[NormalizedDeviceEvent]:
        """Convert vendor payload into normalized events."""

    async def test_connection(self, device: dict[str, Any]) -> dict[str, Any]:
        """Best-effort connectivity check. Override per adapter."""
        return {
            "ok": False,
            "message": f"Test not implemented for adapter '{self.key}'",
        }

    async def poll(self, device: dict[str, Any]) -> list[NormalizedDeviceEvent]:
        """Outbound polling. Default: no events."""
        return []

    def supports(self, *, transport: str, mode: str) -> bool:
        return transport in self.supported_transports and mode in self.supported_modes
