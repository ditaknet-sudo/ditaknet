"""Deep discovery: ARP parsing, OUI, classifier, Docker MAC diagnostics."""

from __future__ import annotations

from ditaknet.discovery.arp_table import _parse_arp_lines, arp_capability_diagnostics
from ditaknet.discovery.classifier import classify_device
from ditaknet.discovery.oui import format_mac, lookup_vendor, normalize_mac
from ditaknet.discovery.result import structured_device_result


def test_arp_result_parsing() -> None:
    text = """
Interface: 192.168.10.50 --- 0x5
  192.168.10.1           00-1a-70-aa-bb-cc     dynamic
  192.168.10.25          aa:bb:cc:dd:ee:ff     dynamic
  192.168.10.99          00-00-00-00-00-00     invalid
"""
    mapping = _parse_arp_lines(text)
    assert mapping["192.168.10.1"] == "00:1A:70:AA:BB:CC"
    assert mapping["192.168.10.25"] == "AA:BB:CC:DD:EE:FF"
    assert "192.168.10.99" not in mapping


def test_mac_vendor_lookup() -> None:
    assert lookup_vendor("00:1A:70:11:22:33") == "MikroTik"
    assert lookup_vendor("00:1C:23:11:22:33") == "Hikvision"
    assert lookup_vendor("00:1B:63:11:22:33") == "Apple"
    assert lookup_vendor("02:11:22:33:44:55") == ""  # locally administered
    assert format_mac("aabbccddeeff") == "AA:BB:CC:DD:EE:FF"
    assert normalize_mac("aa-bb-cc") == "AABBCC"


def test_hostname_detection_via_classifier_evidence() -> None:
    result = classify_device(
        open_ports=set(),
        vendor="Apple",
        mac_address="00:1B:63:11:22:33",
        hostname="Johns-iPhone.local",
        mdns_name="Johns-iPhone.local",
    )
    assert result.detected_type == "phone"
    assert result.confidence < 100
    assert any("iPhone" in r or "phone" in r.lower() or "Apple" in r for r in result.reasons)


def test_unknown_device_fallback() -> None:
    result = classify_device(open_ports=set())
    assert result.detected_type == "unknown"
    assert result.confidence > 0


def test_docker_arp_limitation_diagnostic() -> None:
    items = arp_capability_diagnostics(arp_count=0)
    codes = {item["code"] for item in items}
    assert "arp_table_empty" in codes
    assert "net_raw_capability" in codes


def test_zero_mac_structured_result_safe() -> None:
    payload = structured_device_result(
        {
            "ip_address": "192.168.1.10",
            "mac_address": "",
            "hostname": "",
            "detected_type": "unknown",
            "confidence": 30,
            "discovery_source": "tcp",
            "open_ports": [80],
            "raw_metadata": {"evidence": ["port 80 open"]},
        }
    )
    assert payload["ip"] == "192.168.1.10"
    assert payload["mac"] is None
    assert payload["mac_status"]
    assert isinstance(payload["diagnostics"], list)


def test_topology_does_not_show_fake_mac() -> None:
    payload = structured_device_result(
        {
            "ip_address": "192.168.1.20",
            "mac_address": "00:00:00:00:00:00",
            "detected_type": "unknown",
            "confidence": 20,
        }
    )
    # Invalid/zero MAC must not be presented as a real address.
    assert payload["mac"] is None or payload["mac"] != "00:00:00:00:00:00"


def test_phone_classification_apple_samsung() -> None:
    apple = classify_device(
        open_ports=set(),
        vendor="Apple",
        hostname="iphone-of-anna",
    )
    assert apple.detected_type == "phone"
    samsung = classify_device(
        open_ports=set(),
        vendor="Samsung Electronics",
        hostname="galaxy-s23",
    )
    assert samsung.detected_type == "phone"


def test_camera_classification_hikvision_rtsp() -> None:
    by_vendor = classify_device(
        open_ports={80},
        vendor="Hangzhou Hikvision",
        mac_address="54:C4:15:11:22:33",
    )
    assert by_vendor.detected_type == "camera"
    by_rtsp = classify_device(open_ports={554, 80}, vendor="")
    assert by_rtsp.detected_type == "camera"


def test_router_classification_gateway_and_ports() -> None:
    result = classify_device(
        open_ports={53, 80, 8291},
        vendor="MikroTik",
        is_gateway=True,
        hostname="gateway.lan",
    )
    assert result.detected_type == "router"
    assert result.confidence >= 50
    assert any("gateway" in r.lower() or "Winbox" in r or "MikroTik" in r or "vendor" in r.lower() for r in result.reasons)
