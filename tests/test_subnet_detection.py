"""Tests for LAN vs Docker bridge subnet detection."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
SUBNET_PATH = ROOT / "ditaknet" / "discovery" / "subnet.py"


@pytest.fixture(scope="module")
def subnet():
    spec = importlib.util.spec_from_file_location("ditaknet_subnet_under_test", SUBNET_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_docker_bridge_marked_as_container_subnet(subnet) -> None:
    assert subnet.is_likely_container_subnet("172.18.0.0/16")
    assert subnet.is_likely_container_subnet("172.17.0.0/16")
    assert not subnet.is_likely_container_subnet("192.168.10.0/24")
    assert not subnet.is_likely_container_subnet("10.0.0.0/24")


def test_detect_local_subnets_prefers_env_host_lan(
    subnet, monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DITAKNET_HOST_SUBNETS", "192.168.10.0/24")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setattr(
        subnet.psutil,
        "net_if_addrs",
        lambda: {
            "eth0": [
                SimpleNamespace(
                    family=subnet.socket.AF_INET,
                    address="172.18.0.2",
                    netmask="255.255.0.0",
                )
            ]
        },
    )
    assert subnet.detect_local_subnets() == ["192.168.10.0/24"]
    assert "172.18.0.0/16" in subnet.detect_container_subnets()


def test_detect_local_subnets_reads_host_file(
    subnet, monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("DITAKNET_HOST_SUBNETS", raising=False)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    (tmp_path / "host_subnets.json").write_text(
        json.dumps({"subnets": ["10.20.30.0/24"]}),
        encoding="utf-8",
    )
    monkeypatch.setattr(subnet.psutil, "net_if_addrs", lambda: {})
    assert subnet.detect_local_subnets() == ["10.20.30.0/24"]


def test_suggest_setup_subnet_skips_container_when_lan_present(
    subnet, monkeypatch
) -> None:
    monkeypatch.setenv("DITAKNET_HOST_SUBNETS", "192.168.1.0/24,172.18.0.0/16")
    monkeypatch.setattr(subnet.psutil, "net_if_addrs", lambda: {})
    assert subnet.suggest_setup_subnet() == "192.168.1.0/24"


def test_reject_container_scan_targets(subnet) -> None:
    assert subnet.reject_container_scan_targets(["192.168.10.0/24"]) == ["192.168.10.0/24"]
    try:
        subnet.reject_container_scan_targets(["172.18.0.0/16"])
        assert False, "expected ValueError"
    except ValueError as exc:
        assert "172.18" in str(exc) or "Docker" in str(exc)
