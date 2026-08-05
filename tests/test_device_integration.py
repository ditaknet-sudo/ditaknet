"""Device Integration Server adapters and event normalization."""

from __future__ import annotations

from ditaknet.device_integration.adapters.zkteco_push import ZktecoPushAdapter
from ditaknet.device_integration.events import NormalizedDeviceEvent
from ditaknet.device_integration.mapping import ip_allowed, map_auth_type, map_event_type
from ditaknet.device_integration.registry import adapter_registry
from ditaknet.device_integration import ensure_builtin_adapters


def test_builtin_adapters_registered() -> None:
    ensure_builtin_adapters()
    keys = set(adapter_registry.keys())
    assert {
        "generic_http",
        "generic_tcp",
        "generic_udp",
        "zkteco_push",
        "custom_protocol",
        "raw_capture",
    }.issubset(keys)


def test_zkteco_attlog_normalization() -> None:
    ensure_builtin_adapters()
    adapter = ZktecoPushAdapter()
    device = {
        "id": 1,
        "company": "Acme",
        "office_id": 7,
        "external_device_id": "ZK-1",
        "event_mapping_json": '{"0":"check_in","1":"check_out"}',
        "auth_type_mapping_json": '{"1":"fingerprint","15":"face"}',
        "employee_id_mapping_json": '{"1001":"EMP-1001"}',
    }
    events = adapter.parse_payload(device, "1001\t2026-08-05 10:00:00\t0\t1\n")
    assert len(events) == 1
    event = events[0]
    assert isinstance(event, NormalizedDeviceEvent)
    assert event.company_id == "Acme"
    assert event.office_id == "7"
    assert event.device_id == "ZK-1"
    assert event.employee_external_id == "EMP-1001"
    assert event.event_type == "check_in"
    assert event.authentication_type == "fingerprint"
    assert event.event_time_device.startswith("2026-08-05")
    assert event.raw_payload


def test_mapping_helpers() -> None:
    device = {
        "event_mapping_json": '{"9":"check_out"}',
        "auth_type_mapping_json": '{"face":"face"}',
        "ip_whitelist_json": '["192.168.1.10","10.0.0.*"]',
    }
    assert map_event_type(device, "9") == "check_out"
    assert map_auth_type(device, "face") == "face"
    assert ip_allowed(device, "192.168.1.10")
    assert ip_allowed(device, "10.0.0.55")
    assert not ip_allowed(device, "172.16.0.1")


def test_generic_http_json_list() -> None:
    ensure_builtin_adapters()
    adapter = adapter_registry.get("generic_http")
    assert adapter is not None
    device = {
        "company": "C1",
        "office_id": "",
        "external_device_id": "HTTP-1",
        "event_mapping_json": "{}",
        "auth_type_mapping_json": "{}",
        "employee_id_mapping_json": "{}",
    }
    events = adapter.parse_payload(
        device,
        {"events": [{"employee_id": "42", "event_type": "check_in", "authentication_type": "card"}]},
    )
    assert len(events) == 1
    assert events[0].employee_external_id == "42"
    assert events[0].event_type == "check_in"
    assert events[0].authentication_type == "card"
