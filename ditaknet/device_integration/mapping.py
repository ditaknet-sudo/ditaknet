"""Shared mapping helpers for event / auth / employee fields."""

from __future__ import annotations

import json
from typing import Any

from ditaknet.device_integration.events import NormalizedDeviceEvent, utc_now_iso


def parse_json_map(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if not value:
        return {}
    try:
        parsed = json.loads(str(value))
    except (TypeError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def parse_json_list(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    if not value:
        return []
    try:
        parsed = json.loads(str(value))
    except (TypeError, json.JSONDecodeError):
        return []
    return parsed if isinstance(parsed, list) else []


def map_event_type(device: dict[str, Any], raw_code: Any) -> str:
    mapping = parse_json_map(device.get("event_mapping_json"))
    key = str(raw_code if raw_code is not None else "").strip()
    if key in mapping:
        return str(mapping[key]).strip() or "unknown"
    lowered = key.lower()
    if lowered in {"0", "checkin", "check_in", "in", "attendance"}:
        return "check_in"
    if lowered in {"1", "checkout", "check_out", "out"}:
        return "check_out"
    if "check_in" in mapping.values() and key == "":
        return "check_in"
    return "unknown"


def map_auth_type(device: dict[str, Any], raw_code: Any) -> str:
    mapping = parse_json_map(device.get("auth_type_mapping_json"))
    key = str(raw_code if raw_code is not None else "").strip()
    if key in mapping:
        return str(mapping[key]).strip() or "unknown"
    lowered = key.lower()
    aliases = {
        "0": "password",
        "1": "fingerprint",
        "2": "card",
        "3": "password",
        "4": "card",
        "15": "face",
        "fp": "fingerprint",
        "fingerprint": "fingerprint",
        "card": "card",
        "face": "face",
        "password": "password",
        "pwd": "password",
    }
    return aliases.get(lowered, "unknown")


def map_employee_id(device: dict[str, Any], raw_id: Any) -> str:
    mapping = parse_json_map(device.get("employee_id_mapping_json"))
    key = str(raw_id if raw_id is not None else "").strip()
    if key in mapping:
        return str(mapping[key]).strip()
    return key


def build_event(
    device: dict[str, Any],
    *,
    employee_external_id: str = "",
    event_type: str = "unknown",
    authentication_type: str = "unknown",
    event_time_device: str = "",
    raw_payload: dict[str, Any] | None = None,
) -> NormalizedDeviceEvent:
    return NormalizedDeviceEvent(
        company_id=str(device.get("company") or ""),
        office_id=str(device.get("office_id") or ""),
        device_id=str(device.get("external_device_id") or device.get("id") or ""),
        employee_external_id=map_employee_id(device, employee_external_id),
        event_type=event_type if event_type in {"check_in", "check_out", "unknown"} else map_event_type(device, event_type),
        authentication_type=authentication_type
        if authentication_type in {"fingerprint", "card", "face", "password", "unknown"}
        else map_auth_type(device, authentication_type),
        event_time_device=event_time_device or utc_now_iso(),
        event_time_server=utc_now_iso(),
        raw_payload=raw_payload or {},
    )


def ip_allowed(device: dict[str, Any], source_ip: str) -> bool:
    whitelist = [str(x).strip() for x in parse_json_list(device.get("ip_whitelist_json")) if str(x).strip()]
    if not whitelist:
        return True
    if not source_ip:
        return False
    return source_ip in whitelist or any(source_ip.startswith(prefix.rstrip("*")) for prefix in whitelist if prefix.endswith("*"))
