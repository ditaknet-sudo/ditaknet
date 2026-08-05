"""Configurable Device Integration Server — adapters, ingest, runtime."""

from __future__ import annotations

from ditaknet.device_integration.adapters import ensure_builtin_adapters
from ditaknet.device_integration.events import NormalizedDeviceEvent
from ditaknet.device_integration.registry import adapter_registry

ensure_builtin_adapters()

__all__ = [
    "NormalizedDeviceEvent",
    "adapter_registry",
    "ensure_builtin_adapters",
]
