"""Unified device event contract for all adapters."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any


def utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


@dataclass
class NormalizedDeviceEvent:
    """Common event shape produced by every Device Integration adapter."""

    company_id: str = ""
    office_id: str = ""
    device_id: str = ""
    employee_external_id: str = ""
    event_type: str = "unknown"  # check_in | check_out | unknown
    authentication_type: str = "unknown"  # fingerprint|card|face|password|unknown
    event_time_device: str = ""
    event_time_server: str = field(default_factory=utc_now_iso)
    raw_payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        return payload
