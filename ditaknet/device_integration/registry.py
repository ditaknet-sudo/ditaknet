"""Adapter registry — register manufacturer adapters without changing core."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ditaknet.device_integration.adapters.base import BaseDeviceAdapter


class AdapterRegistry:
    def __init__(self) -> None:
        self._adapters: dict[str, BaseDeviceAdapter] = {}

    def register(self, adapter: BaseDeviceAdapter) -> None:
        key = str(adapter.key).strip()
        if not key:
            raise ValueError("Adapter key is required")
        self._adapters[key] = adapter

    def get(self, key: str) -> BaseDeviceAdapter | None:
        return self._adapters.get(str(key or "").strip())

    def list_adapters(self) -> list[dict[str, str]]:
        return [
            {
                "key": adapter.key,
                "label": adapter.label,
                "description": adapter.description,
                "transports": ",".join(adapter.supported_transports),
                "modes": ",".join(adapter.supported_modes),
            }
            for adapter in sorted(self._adapters.values(), key=lambda a: a.label.lower())
        ]

    def keys(self) -> list[str]:
        return sorted(self._adapters.keys())


adapter_registry = AdapterRegistry()
