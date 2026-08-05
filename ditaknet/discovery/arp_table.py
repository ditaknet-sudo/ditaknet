"""Merge ARP/MAC sources and report Layer-2 visibility diagnostics."""

from __future__ import annotations

import json
import os
import platform
import re
import subprocess
from pathlib import Path
from typing import Any

from loguru import logger

from ditaknet.config import settings
from ditaknet.discovery.diagnostics import running_in_container
from ditaknet.discovery.oui import format_mac


def _parse_arp_lines(text: str) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for line in text.splitlines():
        ip_m = re.search(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b", line)
        mac_m = re.search(
            r"\b([0-9a-fA-F]{2}[:-][0-9a-fA-F]{2}[:-][0-9a-fA-F]{2}[:-][0-9a-fA-F]{2}[:-][0-9a-fA-F]{2}[:-][0-9a-fA-F]{2})\b",
            line,
        )
        if not ip_m or not mac_m:
            continue
        ip = ip_m.group(1)
        mac = format_mac(mac_m.group(1))
        if not mac or mac in ("00:00:00:00:00:00", "FF:FF:FF:FF:FF:FF"):
            continue
        mapping[ip] = mac
    return mapping


def _read_proc_arp() -> dict[str, str]:
    if platform.system().lower() != "linux":
        return {}
    arp_path = Path("/proc/net/arp")
    if not arp_path.exists():
        return {}
    mapping: dict[str, str] = {}
    for line in arp_path.read_text(encoding="utf-8", errors="ignore").splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 4:
            mac = format_mac(parts[3])
            if mac and mac != "00:00:00:00:00:00":
                mapping[parts[0]] = mac
    return mapping


def _read_arp_command() -> dict[str, str]:
    try:
        output = subprocess.check_output(["arp", "-a"], text=True, timeout=3, errors="ignore")
    except Exception:
        return {}
    return _parse_arp_lines(output)


def _read_host_sync_file() -> dict[str, str]:
    """Optional JSON map written by scripts/sync-host-arp.ps1 on the Windows host."""
    candidates = [
        settings.data_dir_path / "host_arp.json",
        Path(settings.data_dir) / "host_arp.json",
    ]
    for path in candidates:
        if not path.exists():
            continue
        try:
            payload: Any = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Invalid host ARP sync file {}: {}", path, exc)
            continue
        if isinstance(payload, dict):
            return {
                str(ip).strip(): format_mac(str(mac))
                for ip, mac in payload.items()
                if ip and format_mac(str(mac))
            }
    return {}


def net_raw_available() -> bool:
    """Best-effort check that raw sockets / NET_RAW may be usable."""
    if platform.system().lower() != "linux":
        return True
    try:
        import socket

        sock = socket.socket(socket.AF_INET, socket.SOCK_RAW, socket.IPPROTO_ICMP)
        sock.close()
        return True
    except PermissionError:
        return False
    except OSError:
        return False


def container_network_mode_hint() -> str:
    if not running_in_container():
        return "host"
    # Docker often exposes hostname == container id; network mode is not always readable.
    if Path("/sys/class/net/eth0").exists() and not Path("/sys/class/net/host0").exists():
        # Heuristic: default bridge has docker0 gateway-like routes; treat as bridge.
        return os.environ.get("DITAKNET_NETWORK_MODE", "bridge")
    return os.environ.get("DITAKNET_NETWORK_MODE", "unknown")


def arp_capability_diagnostics(*, arp_count: int | None = None) -> list[dict[str, str]]:
    """Human-readable diagnostics for MAC/ARP limitations."""
    from ditaknet.discovery.diagnostics import diagnostic

    items: list[dict[str, str]] = []
    in_container = running_in_container()
    mode = container_network_mode_hint()
    raw_ok = net_raw_available()
    count = arp_count if arp_count is not None else len(read_arp_table())

    items.append(
        diagnostic(
            "container_network_mode",
            f"Network mode: {mode}",
            "Container network mode affects Layer-2 ARP visibility.",
            severity="info",
        )
    )
    items.append(
        diagnostic(
            "net_raw_capability",
            "NET_RAW available" if raw_ok else "NET_RAW not available",
            "ICMP/raw probing may require NET_RAW capability in Docker.",
            severity="info" if raw_ok else "warning",
        )
    )
    if in_container and mode == "bridge":
        items.append(
            diagnostic(
                "docker_bridge_mac_limit",
                "MAC discovery limited by Docker bridge mode",
                "Bridge networking is not on the LAN Layer-2 segment. Prefer host networking, macvlan, "
                "or import router ARP/DHCP tables. Host sync file data/host_arp.json can also help on Windows.",
                severity="warning",
            )
        )
        items.append(
            diagnostic(
                "recommend_host_network",
                "Host network / macvlan recommended for ARP",
                "Use docker-compose.host-network.yml on Linux/TrueNAS, or sync host ARP into /app/data/host_arp.json.",
                severity="info",
            )
        )
    if count == 0:
        items.append(
            diagnostic(
                "arp_table_empty",
                "Local ARP table has no LAN MAC mappings",
                "No IP→MAC pairs were found from /proc/net/arp, arp -a, or host_arp.json.",
                severity="warning",
            )
        )
    else:
        items.append(
            diagnostic(
                "arp_table_entries",
                f"ARP table entries available: {count}",
                "MAC addresses will be attached only when an IP appears in ARP/DHCP/router sources.",
                severity="info",
            )
        )
    return items


def read_arp_table() -> dict[str, str]:
    """Best-effort merged ARP table for the monitored LAN."""
    merged: dict[str, str] = {}
    for source in (_read_proc_arp(), _read_arp_command(), _read_host_sync_file()):
        for ip, mac in source.items():
            formatted = format_mac(mac)
            if formatted:
                merged[ip] = formatted
    return merged
