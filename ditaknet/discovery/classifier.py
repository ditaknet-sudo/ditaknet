"""Device type classification from ports, vendor, hostname, and metadata evidence."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ditaknet.discovery.oui import lookup_vendor
from ditaknet.discovery.ports import (
    CAMERA_PORTS,
    NAS_PORTS,
    PRINTER_PORTS,
    ROUTER_PORTS,
    SERVER_PORTS,
    WEB_PORTS,
    WINDOWS_PORTS,
)

# Public taxonomy used by deep discovery UI/API.
PUBLIC_DEVICE_TYPES = (
    "router",
    "switch",
    "server",
    "nas",
    "camera",
    "printer",
    "phone",
    "tablet",
    "workstation",
    "laptop",
    "smart_tv",
    "iot",
    "unknown",
)

# Includes legacy aliases kept for scoring/backward compatibility with stored rows.
DEVICE_TYPES = PUBLIC_DEVICE_TYPES + (
    "access_point",
    "nvr",
    "dvr",
    "pc",
    "mac",
    "mobile_phone",
    "linux_server",
    "windows_server",
    "web_interface",
    "website",
)

_PUBLIC_ALIASES = {
    "mobile_phone": "phone",
    "pc": "workstation",
    "mac": "laptop",
    "linux_server": "server",
    "windows_server": "server",
    "nvr": "camera",
    "dvr": "camera",
    "access_point": "router",
    "web_interface": "iot",
    "website": "server",
}


@dataclass
class ClassificationResult:
    detected_type: str = "unknown"
    confidence: int = 0
    signals: list[str] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)

    def public_type(self) -> str:
        return _PUBLIC_ALIASES.get(self.detected_type, self.detected_type)


def _evidence_for_port(port: int) -> str:
    return f"port {port} open"


def _normalize_public(result: ClassificationResult) -> ClassificationResult:
    public = result.public_type()
    reasons = list(result.evidence or result.reasons or [])
    # Never claim 100% unless evidence is very strong.
    confidence = int(result.confidence or 0)
    if confidence >= 100:
        confidence = 95 if len(reasons) >= 3 else 90
    return ClassificationResult(
        detected_type=public if public in {
            "router", "switch", "server", "nas", "camera", "printer",
            "phone", "tablet", "workstation", "laptop", "smart_tv", "iot", "unknown",
        } else "unknown",
        confidence=max(0, min(95, confidence)),
        signals=result.signals,
        evidence=reasons,
        reasons=reasons,
    )


def classify_device(
    *,
    open_ports: set[int],
    vendor: str = "",
    mac_address: str = "",
    http_server: str = "",
    http_title: str = "",
    hostname: str = "",
    mdns_name: str = "",
    ssdp_type: str = "",
    snmp_descr: str = "",
    onvif_hint: bool = False,
    is_gateway: bool = False,
    dhcp_hostname: str = "",
) -> ClassificationResult:
    """Estimate device type with confidence 0–95 using evidence only."""
    vendor = vendor or lookup_vendor(mac_address)
    host_label = (hostname or mdns_name or dhcp_hostname or "").lower()
    scores: dict[str, int] = {t: 0 for t in DEVICE_TYPES}
    signals: list[str] = []
    evidence: list[str] = []

    if is_gateway:
        scores["router"] += 40
        signals.append("gateway_ip")
        evidence.append("gateway IP detected")

    camera_signature_ports = CAMERA_PORTS - {80, 443}
    if open_ports & camera_signature_ports:
        scores["camera"] += 40
        signals.append("camera_ports")
        for port in sorted(open_ports & camera_signature_ports):
            evidence.append(_evidence_for_port(port))
    if 554 in open_ports:
        scores["camera"] += 25
        scores["nvr"] += 15
        scores["dvr"] += 15
        signals.append("rtsp_ports")
        evidence.append(_evidence_for_port(554))
    if onvif_hint:
        scores["camera"] += 25
        signals.append("onvif")
        evidence.append("ONVIF port pattern detected")

    if open_ports & PRINTER_PORTS:
        scores["printer"] += 50
        signals.append("printer_ports")
        for port in sorted(open_ports & PRINTER_PORTS):
            evidence.append(_evidence_for_port(port))

    has_rdp = 3389 in open_ports
    has_smb = bool(open_ports & {445, 139})
    if has_rdp:
        scores["windows_server"] += 40
        signals.append("rdp")
        evidence.append(_evidence_for_port(3389))
    if has_smb:
        scores["windows_server"] += 15
        evidence.append(_evidence_for_port(445 if 445 in open_ports else 139))

    has_ssh = 22 in open_ports
    if has_ssh and not (open_ports & WINDOWS_PORTS):
        scores["linux_server"] += 20
        signals.append("ssh")
        evidence.append(_evidence_for_port(22))

    if open_ports & {3306, 5432, 6379}:
        scores["linux_server"] += 25
        signals.append("db_ports")
        for port in sorted(open_ports & {3306, 5432, 6379}):
            evidence.append(_evidence_for_port(port))

    if has_smb and open_ports & {5000, 5001}:
        scores["nas"] += 45
        signals.append("nas_ports")
        evidence.append("SMB and NAS web ports open")
    elif open_ports & NAS_PORTS and len(open_ports & NAS_PORTS) >= 3:
        scores["nas"] += 20
        signals.append("nas_ports")

    if 53 in open_ports:
        scores["router"] += 20
        evidence.append(_evidence_for_port(53))
    if 8291 in open_ports:
        scores["router"] += 35
        signals.append("winbox")
        evidence.append("MikroTik Winbox port 8291 open")

    if open_ports & ROUTER_PORTS and len(open_ports) <= 6:
        scores["router"] += 20
        signals.append("router_ports")

    if vendor:
        vl = vendor.lower()
        if "hikvision" in vl or "dahua" in vl:
            scores["camera"] += 40
            signals.append("vendor_camera")
            evidence.append(f"MAC vendor {vendor}")
        if "apple" in vl:
            if any(token in host_label for token in ("iphone", "phone", "ipod")):
                scores["mobile_phone"] += 50
                signals.append("vendor_apple_phone")
                evidence.append(f"MAC vendor {vendor}")
                evidence.append("hostname suggests iPhone")
            elif any(token in host_label for token in ("ipad", "tablet")):
                scores["tablet"] += 50
                evidence.append(f"MAC vendor {vendor}")
                evidence.append("hostname suggests iPad/tablet")
            elif any(token in host_label for token in ("macbook", "mac-mini", "imac", "macbookpro", "macbookair")):
                scores["mac"] += 45
                evidence.append(f"MAC vendor {vendor}")
                evidence.append("hostname suggests Mac laptop/desktop")
            else:
                scores["mac"] += 30
                evidence.append(f"MAC vendor {vendor}")
        if "samsung" in vl:
            if any(token in host_label for token in ("galaxy", "phone", "android", "sm-")):
                scores["mobile_phone"] += 50
                evidence.append(f"MAC vendor {vendor}")
                evidence.append("hostname suggests Samsung phone")
            elif any(token in host_label for token in ("tv", "tizen", "smart-tv")):
                scores["smart_tv"] += 45
                evidence.append(f"MAC vendor {vendor}")
                evidence.append("hostname suggests smart TV")
            else:
                scores["mobile_phone"] += 20
                evidence.append(f"MAC vendor {vendor}")
        if any(token in vl for token in ("dell", "lenovo", "asus", "acer", "msi", "microsoft")):
            scores["pc"] += 30
            signals.append("vendor_pc")
            evidence.append(f"MAC vendor {vendor}")
        if any(token in vl for token in ("cisco", "mikrotik", "tp-link", "ubiquiti", "netgear")):
            scores["router"] += 25
            scores["access_point"] += 10
            signals.append("vendor_network")
            evidence.append(f"MAC vendor {vendor}")
        if "synology" in vl or "qnap" in vl:
            scores["nas"] += 40
            signals.append("vendor_nas")
            evidence.append(f"MAC vendor {vendor}")
        if any(token in vl for token in ("hewlett", "hp ", "canon", "epson", "brother")):
            scores["printer"] += 30
            signals.append("vendor_printer")
            evidence.append(f"MAC vendor {vendor}")
        if "espressif" in vl or "grandstream" in vl:
            scores["iot"] += 35
            evidence.append(f"MAC vendor {vendor}")

    if http_title:
        tl = http_title.lower()
        if any(token in tl for token in ("router", "gateway", "mikrotik", "winbox")):
            scores["router"] += 25
            evidence.append(f"HTTP title: {http_title[:80]}")
        if "camera" in tl or "ipcam" in tl:
            scores["camera"] += 25
            evidence.append(f"HTTP title: {http_title[:80]}")
        if "nvr" in tl or "dvr" in tl:
            scores["camera"] += 25
            evidence.append(f"HTTP title: {http_title[:80]}")
        if "printer" in tl:
            scores["printer"] += 25
            evidence.append(f"HTTP title: {http_title[:80]}")

    if http_server:
        sl = http_server.lower()
        if "nginx" in sl or "apache" in sl:
            scores["linux_server"] += 5

    if mdns_name:
        ml = mdns_name.lower()
        if "printer" in ml:
            scores["printer"] += 15
            evidence.append(f"mDNS name suggests printer ({mdns_name})")
        if "nas" in ml or "synology" in ml:
            scores["nas"] += 20
            evidence.append(f"mDNS name suggests NAS ({mdns_name})")
        if "apple-tv" in ml or "chromecast" in ml or "roku" in ml:
            scores["smart_tv"] += 30
            evidence.append(f"mDNS name suggests media device ({mdns_name})")
        if "iphone" in ml:
            scores["mobile_phone"] += 35
            evidence.append(f"mDNS hostname contains iPhone ({mdns_name})")

    if host_label:
        if any(token in host_label for token in ("iphone", "galaxy", "pixel", "phone", "android", "mobile", "sm-")):
            scores["mobile_phone"] += 45
            evidence.append(f"hostname suggests phone ({hostname or mdns_name or dhcp_hostname})")
        if any(token in host_label for token in ("ipad", "tablet", "tab-")):
            scores["tablet"] += 45
            evidence.append(f"hostname suggests tablet ({hostname or mdns_name or dhcp_hostname})")
        if any(token in host_label for token in ("macbook", "laptop", "notebook")):
            scores["mac"] += 40
            scores["laptop"] += 40
            evidence.append(f"hostname suggests laptop ({hostname or mdns_name or dhcp_hostname})")
        if any(token in host_label for token in ("desktop", "pc-", "-pc", "workstation", "optiplex", "thinkcentre")):
            scores["pc"] += 35
            evidence.append(f"hostname suggests workstation ({hostname or mdns_name or dhcp_hostname})")
        if any(token in host_label for token in ("tv", "bravia", "smart-tv", "apple-tv", "firetv")):
            scores["smart_tv"] += 40
            evidence.append(f"hostname suggests smart TV ({hostname or mdns_name or dhcp_hostname})")
        if any(token in host_label for token in ("cam", "ipcam", "nvr", "hikvision", "dahua")):
            scores["camera"] += 30
            evidence.append(f"hostname suggests camera ({hostname or mdns_name or dhcp_hostname})")
        if any(token in host_label for token in ("printer", "canon", "epson", "brother", "hp-")):
            scores["printer"] += 30
            evidence.append(f"hostname suggests printer ({hostname or mdns_name or dhcp_hostname})")
        if any(token in host_label for token in ("switch", "sw-", "-sw")):
            scores["switch"] += 35
            evidence.append(f"hostname suggests switch ({hostname or mdns_name or dhcp_hostname})")
        if any(token in host_label for token in ("router", "gateway", "cpe", "mikrotik")):
            scores["router"] += 30
            evidence.append(f"hostname suggests router ({hostname or mdns_name or dhcp_hostname})")
        if any(token in host_label for token in ("vacuum", "robot", "iot", "esp", "sensor")):
            scores["iot"] += 30
            evidence.append(f"hostname suggests IoT ({hostname or mdns_name or dhcp_hostname})")

    if snmp_descr:
        sn = snmp_descr.lower()
        if "switch" in sn:
            scores["switch"] += 35
            evidence.append("SNMP description mentions switch")
        if "router" in sn:
            scores["router"] += 25
            evidence.append("SNMP description mentions router")
        if "camera" in sn or "ipcam" in sn:
            scores["camera"] += 25
            evidence.append("SNMP description mentions camera")

    if 161 in open_ports and len(open_ports) <= 4 and not (open_ports & WEB_PORTS):
        scores["switch"] += 20
        scores["router"] += 10
        evidence.append("SNMP-only or minimal management ports")

    if open_ports & WEB_PORTS and not any(
        scores[t] >= 25 for t in ("camera", "nvr", "router", "nas", "printer", "windows_server", "linux_server")
    ):
        scores["web_interface"] += 20
        evidence.append("HTTP/HTTPS response without stronger device type")

    if open_ports & SERVER_PORTS and scores["linux_server"] < 25 and scores["windows_server"] < 25:
        scores["linux_server"] += 5

    best_type = max(scores, key=lambda k: scores[k])
    best_score = scores[best_type]

    if not open_ports and not vendor and not http_title and not is_gateway and not host_label:
        return _normalize_public(
            ClassificationResult(
                "unknown",
                25,
                signals or ["reachable_only"],
                evidence or ["host observed but no open ports or metadata"],
                evidence or ["host observed but no open ports or metadata"],
            )
        )

    if best_score <= 0:
        return _normalize_public(
            ClassificationResult(
                "unknown",
                30,
                signals or ["no_signals"],
                evidence or ["reachable with insufficient classification evidence"],
                evidence or ["reachable with insufficient classification evidence"],
            )
        )

    confidence = min(95, 25 + best_score)

    if best_type == "windows_server" and not (has_rdp or has_smb):
        best_type = "unknown"
        confidence = 30
    elif best_type == "windows_server" and has_smb and not has_rdp:
        confidence = min(confidence, 55)

    if best_type == "linux_server":
        if not has_ssh:
            best_type = "unknown"
            confidence = 30
        elif not (vendor or http_title or mdns_name) and not (open_ports & {3306, 5432, 6379}):
            confidence = min(confidence, 55)

    if best_type in {"camera", "nvr"} and 554 not in open_ports and not onvif_hint and "hikvision" not in vendor.lower() and "dahua" not in vendor.lower():
        confidence = min(confidence, 50)

    if best_type == "web_interface":
        confidence = min(confidence, 55)

    return _normalize_public(
        ClassificationResult(best_type, confidence, signals, evidence, evidence)
    )


def classification_from_metadata(metadata: dict[str, Any]) -> ClassificationResult:
    ports = set(metadata.get("open_ports") or [])
    return classify_device(
        open_ports=ports,
        vendor=str(metadata.get("vendor") or ""),
        mac_address=str(metadata.get("mac_address") or ""),
        http_server=str(metadata.get("http_server") or ""),
        http_title=str(metadata.get("http_title") or ""),
        mdns_name=str(metadata.get("mdns_name") or metadata.get("dns_name") or ""),
        hostname=str(
            metadata.get("hostname")
            or metadata.get("dns_name")
            or metadata.get("mdns_name")
            or ""
        ),
        ssdp_type=str(metadata.get("ssdp_type") or ""),
        snmp_descr=str(metadata.get("snmp_descr") or ""),
        onvif_hint=bool(metadata.get("onvif_hint")),
        is_gateway=bool(metadata.get("is_gateway")),
        dhcp_hostname=str(metadata.get("dhcp_hostname") or ""),
    )
