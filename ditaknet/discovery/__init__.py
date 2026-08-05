"""Safe, rate-limited network discovery for private/local subnets only."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ditaknet.discovery.scheduler import DiscoveryScheduler

__all__ = ["DiscoveryScheduler"]


def __getattr__(name: str):
    if name == "DiscoveryScheduler":
        from ditaknet.discovery.scheduler import DiscoveryScheduler as _DiscoveryScheduler

        return _DiscoveryScheduler
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
