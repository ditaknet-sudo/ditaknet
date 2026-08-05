"""Regression tests for discovery resource and concurrency limits."""

from __future__ import annotations

import asyncio

import pytest

from ditaknet.discovery.scheduler import DiscoveryScheduler
from ditaknet.discovery.subnet import normalize_subnets, validate_scan_size


def test_scan_size_rejects_network_that_can_exhaust_memory() -> None:
    subnets = normalize_subnets(["10.0.0.0/8"])

    with pytest.raises(ValueError, match="configured limit"):
        validate_scan_size(subnets, 4096)


def test_scan_size_accepts_typical_lan() -> None:
    subnets = normalize_subnets(["192.168.1.0/24"])

    assert validate_scan_size(subnets, 4096) == 254


def test_discovery_scheduler_rejects_overlapping_scans(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def exercise() -> None:
        scheduler = DiscoveryScheduler()
        blocker = asyncio.Event()

        async def blocked_scan(*_args, **_kwargs) -> None:
            await blocker.wait()

        monkeypatch.setattr(scheduler, "_run_scan", blocked_scan)
        await scheduler.start_scan(1, ["192.168.1.0/24"])
        try:
            with pytest.raises(RuntimeError, match="already running"):
                await scheduler.start_scan(2, ["192.168.2.0/24"])
        finally:
            await scheduler.shutdown()

    asyncio.run(exercise())
