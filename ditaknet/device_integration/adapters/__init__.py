"""Built-in Device Integration adapters."""

from __future__ import annotations

from ditaknet.device_integration.adapters.custom import CustomProtocolAdapter
from ditaknet.device_integration.adapters.generic_http import GenericHttpAdapter
from ditaknet.device_integration.adapters.generic_tcp import GenericTcpAdapter
from ditaknet.device_integration.adapters.generic_udp import GenericUdpAdapter
from ditaknet.device_integration.adapters.raw_capture import RawCaptureAdapter
from ditaknet.device_integration.adapters.zkteco_push import ZktecoPushAdapter
from ditaknet.device_integration.registry import adapter_registry

_BUILTINS_LOADED = False


def ensure_builtin_adapters() -> None:
    global _BUILTINS_LOADED
    if _BUILTINS_LOADED:
        return
    for adapter in (
        GenericHttpAdapter(),
        GenericTcpAdapter(),
        GenericUdpAdapter(),
        ZktecoPushAdapter(),
        CustomProtocolAdapter(),
        RawCaptureAdapter(),
    ):
        adapter_registry.register(adapter)
    _BUILTINS_LOADED = True
