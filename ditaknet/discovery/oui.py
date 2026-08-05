"""Local OUI/vendor resolver with embedded map and optional cache file."""

from __future__ import annotations

import json
from pathlib import Path

from ditaknet.config import settings

# Common OUIs (uppercase, no separators). Not a full IEEE database.
_OUI_VENDORS: dict[str, str] = {
    "00000C": "Cisco",
    "001A11": "Google",
    "001A2B": "Cisco",
    "001A70": "MikroTik",
    "001A79": "Huawei",
    "001A92": "Huawei",
    "001B63": "Apple",
    "001B78": "Intel Corporate",
    "001C23": "Hikvision",
    "001CF0": "D-Link",
    "001D0F": "TP-Link",
    "001E10": "Huawei",
    "001E64": "Intel Corporate",
    "001E8A": "TP-Link",
    "001F3B": "Intel Corporate",
    "0021CC": "Hikvision",
    "002191": "TP-Link",
    "0022CF": "Ubiquiti",
    "002454": "Samsung",
    "002590": "TP-Link",
    "00269D": "MikroTik",
    "0026BB": "Apple",
    "003048": "Supermicro",
    "004096": "Cisco",
    "005056": "VMware",
    "080027": "VirtualBox",
    "0C9D92": "ASUS",
    "14CC20": "TP-Link",
    "18E829": "Ubiquiti",
    "24A43C": "Ubiquiti",
    "28E31F": "Xiaomi",
    "28EE52": "Raspberry Pi",
    "34CE00": "Xiaomi",
    "3C52A1": "Hewlett Packard",
    "3C970E": "Intel Corporate",
    "44D1FA": "Xiaomi",
    "48D705": "Hewlett Packard",
    "4C66A8": "Xiaomi",
    "50C7BF": "TP-Link",
    "5C260A": "Dell",
    "640980": "Xiaomi",
    "6C3B6B": "Netgear",
    "708BCD": "D-Link",
    "7C10C9": "ASUS",
    "7C25DA": "FN-LINK",
    "7C5CF8": "Intel Corporate",
    "8CBEBE": "Xiaomi",
    "A4C138": "Samsung Electronics",
    "B827EB": "Raspberry Pi",
    "BC6EE2": "Intel Corporate",
    "C074AD": "Grandstream",
    "C0C1C0": "Cisco-Linksys",
    "CCD843": "Xiaomi",
    "D05099": "ASUSTek",
    "D850E6": "ASUS",
    "E45F01": "Raspberry Pi",
    "F0B429": "Xiaomi",
    "F48B32": "Xiaomi",
    "F4B19C": "AltoBeam",
    "F832E4": "ASUS",
    "F8F082": "NAGTECH",
    "FCAA14": "Synology",
    # Dahua / camera vendors
    "3CEF8C": "Hangzhou Hikvision",
    "4447CC": "Hangzhou Hikvision",
    "54C415": "Hangzhou Hikvision",
    "BCAD28": "Hangzhou Hikvision",
    "C056E3": "Hangzhou Hikvision",
    "2CF432": "Espressif (IoT)",
    "84F3EB": "Espressif (IoT)",
    "A020A6": "Espressif (IoT)",
    "DC4F22": "Espressif (IoT)",
    # Printers
    "0026AB": "Seiko Epson",
    "001E8F": "Canon",
    "002268": "Hewlett Packard",
    # Phones / tablets
    "ACBC32": "Apple",
    "F0D1A9": "Apple",
    "3C0754": "Apple",
    "A4B197": "Samsung Electronics",
    "8C71F8": "Samsung Electronics",
}

_cache_loaded = False
_cache_vendors: dict[str, str] = {}


def normalize_mac(mac: str | None) -> str:
    if not mac:
        return ""
    return "".join(ch for ch in mac.upper() if ch in "0123456789ABCDEF")


def format_mac(mac: str | None) -> str:
    """Return colon-separated MAC or empty when unknown/invalid."""
    normalized = normalize_mac(mac)
    if len(normalized) != 12:
        return ""
    if normalized in {"000000000000", "FFFFFFFFFFFF"}:
        return ""
    return ":".join(normalized[i : i + 2] for i in range(0, 12, 2))


def is_locally_administered(mac: str | None) -> bool:
    """True for randomized/private MACs (common on phones)."""
    normalized = normalize_mac(mac)
    if len(normalized) < 2:
        return False
    try:
        first = int(normalized[0:2], 16)
    except ValueError:
        return False
    return bool(first & 0x02)


def _cache_path() -> Path:
    return settings.data_dir_path / "oui_cache.json"


def _ensure_cache_loaded() -> None:
    global _cache_loaded, _cache_vendors
    if _cache_loaded:
        return
    _cache_loaded = True
    path = _cache_path()
    if not path.exists():
        return
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    if isinstance(payload, dict):
        _cache_vendors = {
            str(k).upper().replace(":", "").replace("-", "")[:6]: str(v)
            for k, v in payload.items()
            if k and v
        }


def save_vendor_cache(extra: dict[str, str] | None = None) -> Path:
    """Persist merged OUI map under /app/data for reuse across restarts."""
    _ensure_cache_loaded()
    merged = dict(_OUI_VENDORS)
    merged.update(_cache_vendors)
    if extra:
        merged.update(
            {
                str(k).upper().replace(":", "").replace("-", "")[:6]: str(v)
                for k, v in extra.items()
                if k and v
            }
        )
    path = _cache_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(merged, indent=2, sort_keys=True), encoding="utf-8")
    _cache_vendors = {k: v for k, v in merged.items() if k not in _OUI_VENDORS}
    return path


def lookup_vendor(mac: str | None) -> str:
    """Return vendor from MAC OUI, or empty string when unknown."""
    normalized = normalize_mac(mac)
    if len(normalized) < 6:
        return ""
    if is_locally_administered(normalized):
        return ""
    prefix = normalized[:6]
    _ensure_cache_loaded()
    return _cache_vendors.get(prefix) or _OUI_VENDORS.get(prefix, "")
