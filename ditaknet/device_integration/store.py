"""SQLite persistence for Device Integration Server (under DATA_DIR)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from ditaknet import database as db

_DEVICE_COLUMNS = (
    "name",
    "enabled",
    "host",
    "transport",
    "listen_port",
    "external_device_id",
    "auth_secret",
    "company",
    "office_id",
    "device_model",
    "adapter_key",
    "mode",
    "connection_timeout_seconds",
    "retry_interval_seconds",
    "timezone",
    "event_mapping_json",
    "auth_type_mapping_json",
    "employee_id_mapping_json",
    "custom_field_mapping_json",
    "ip_whitelist_json",
    "raw_packet_capture",
    "connection_status",
    "last_connection_at",
    "last_received_data",
    "last_error",
)


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _row(row: Any) -> dict[str, Any]:
    return dict(row) if row is not None else {}


def _json_dump(value: Any, default: str) -> str:
    if value is None:
        return default
    if isinstance(value, str):
        return value
    return json.dumps(value)


async def list_devices(*, include_disabled: bool = True) -> list[dict[str, Any]]:
    conn = await db.get_db()
    if include_disabled:
        rows = await conn.execute_fetchall(
            "SELECT * FROM integration_devices ORDER BY name COLLATE NOCASE, id"
        )
    else:
        rows = await conn.execute_fetchall(
            "SELECT * FROM integration_devices WHERE enabled = 1 ORDER BY name COLLATE NOCASE, id"
        )
    return [_row(r) for r in rows]


async def get_device(device_id: int) -> dict[str, Any] | None:
    conn = await db.get_db()
    rows = await conn.execute_fetchall(
        "SELECT * FROM integration_devices WHERE id = ?", (int(device_id),)
    )
    return _row(rows[0]) if rows else None


async def get_device_by_external_id(external_device_id: str) -> dict[str, Any] | None:
    conn = await db.get_db()
    rows = await conn.execute_fetchall(
        "SELECT * FROM integration_devices WHERE external_device_id = ? ORDER BY id LIMIT 1",
        (str(external_device_id or "").strip(),),
    )
    return _row(rows[0]) if rows else None


async def create_device(fields: dict[str, Any]) -> dict[str, Any]:
    conn = await db.get_db()
    now = _now()
    cursor = await conn.execute(
        """
        INSERT INTO integration_devices (
            name, enabled, host, transport, listen_port, external_device_id, auth_secret,
            company, office_id, device_model, adapter_key, mode,
            connection_timeout_seconds, retry_interval_seconds, timezone,
            event_mapping_json, auth_type_mapping_json, employee_id_mapping_json,
            custom_field_mapping_json, ip_whitelist_json, raw_packet_capture,
            connection_status, last_connection_at, last_received_data, last_error,
            created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            str(fields.get("name") or "Device").strip()[:120],
            1 if fields.get("enabled", True) else 0,
            str(fields.get("host") or "").strip()[:255],
            str(fields.get("transport") or "http").strip().lower()[:16],
            int(fields.get("listen_port") or 0),
            str(fields.get("external_device_id") or "").strip()[:120],
            str(fields.get("auth_secret") or ""),
            str(fields.get("company") or "").strip()[:120],
            int(fields["office_id"]) if fields.get("office_id") not in (None, "", 0, "0") else None,
            str(fields.get("device_model") or "").strip()[:120],
            str(fields.get("adapter_key") or "generic_http").strip()[:64],
            str(fields.get("mode") or "push").strip().lower()[:16],
            int(fields.get("connection_timeout_seconds") or 5),
            int(fields.get("retry_interval_seconds") or 30),
            str(fields.get("timezone") or "UTC").strip()[:64],
            _json_dump(fields.get("event_mapping_json"), "{}"),
            _json_dump(fields.get("auth_type_mapping_json"), "{}"),
            _json_dump(fields.get("employee_id_mapping_json"), "{}"),
            _json_dump(fields.get("custom_field_mapping_json"), "{}"),
            _json_dump(fields.get("ip_whitelist_json"), "[]"),
            1 if fields.get("raw_packet_capture") else 0,
            str(fields.get("connection_status") or "unknown")[:32],
            fields.get("last_connection_at"),
            str(fields.get("last_received_data") or "")[:4000],
            str(fields.get("last_error") or "")[:2000],
            now,
            now,
        ),
    )
    await conn.commit()
    created = await get_device(int(cursor.lastrowid))
    assert created is not None
    return created


async def update_device(device_id: int, fields: dict[str, Any]) -> dict[str, Any] | None:
    existing = await get_device(device_id)
    if not existing:
        return None
    conn = await db.get_db()
    sets: list[str] = []
    vals: list[Any] = []
    for key in _DEVICE_COLUMNS:
        if key not in fields:
            continue
        value = fields[key]
        if key in {"enabled", "raw_packet_capture"}:
            value = 1 if value in (True, 1, "1", "true", "on", "yes") else 0
        elif key in {"listen_port", "connection_timeout_seconds", "retry_interval_seconds"}:
            value = int(value or 0)
        elif key == "office_id":
            value = int(value) if value not in (None, "", 0, "0") else None
        elif key.endswith("_json"):
            value = _json_dump(value, "[]" if "whitelist" in key else "{}")
        sets.append(f"{key} = ?")
        vals.append(value)
    if not sets:
        return existing
    sets.append("updated_at = ?")
    vals.append(_now())
    vals.append(int(device_id))
    await conn.execute(
        f"UPDATE integration_devices SET {', '.join(sets)} WHERE id = ?",
        vals,
    )
    await conn.commit()
    return await get_device(device_id)


async def delete_device(device_id: int) -> bool:
    conn = await db.get_db()
    cursor = await conn.execute("DELETE FROM integration_devices WHERE id = ?", (int(device_id),))
    await conn.commit()
    return cursor.rowcount > 0


async def set_device_enabled(device_id: int, enabled: bool) -> dict[str, Any] | None:
    return await update_device(device_id, {"enabled": enabled})


async def touch_connection(
    device_id: int,
    *,
    status: str,
    last_received_data: str = "",
    error: str = "",
) -> None:
    await update_device(
        device_id,
        {
            "connection_status": status,
            "last_connection_at": _now(),
            "last_received_data": (last_received_data or "")[:4000],
            "last_error": (error or "")[:2000],
        },
    )


async def insert_event(device_pk: int, event: dict[str, Any]) -> int:
    conn = await db.get_db()
    cursor = await conn.execute(
        """
        INSERT INTO integration_device_events (
            device_id, company_id, office_id, external_device_id, employee_external_id,
            event_type, authentication_type, event_time_device, event_time_server, raw_payload_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            int(device_pk),
            str(event.get("company_id") or ""),
            str(event.get("office_id") or ""),
            str(event.get("device_id") or ""),
            str(event.get("employee_external_id") or ""),
            str(event.get("event_type") or "unknown"),
            str(event.get("authentication_type") or "unknown"),
            str(event.get("event_time_device") or ""),
            str(event.get("event_time_server") or _now()),
            json.dumps(event.get("raw_payload") or {}),
            _now(),
        ),
    )
    await conn.commit()
    return int(cursor.lastrowid)


async def list_events(device_id: int, *, limit: int = 100) -> list[dict[str, Any]]:
    conn = await db.get_db()
    rows = await conn.execute_fetchall(
        """
        SELECT * FROM integration_device_events
        WHERE device_id = ?
        ORDER BY id DESC
        LIMIT ?
        """,
        (int(device_id), int(limit)),
    )
    return [_row(r) for r in rows]


async def add_log(
    device_id: int | None,
    level: str,
    message: str,
    *,
    detail_json: dict[str, Any] | None = None,
) -> None:
    conn = await db.get_db()
    await conn.execute(
        """
        INSERT INTO integration_device_logs (device_id, level, message, detail_json, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            int(device_id) if device_id is not None else None,
            str(level or "info")[:16],
            str(message or "")[:2000],
            json.dumps(detail_json or {}),
            _now(),
        ),
    )
    await conn.commit()


async def list_logs(device_id: int | None = None, *, limit: int = 200) -> list[dict[str, Any]]:
    conn = await db.get_db()
    if device_id is None:
        rows = await conn.execute_fetchall(
            "SELECT * FROM integration_device_logs ORDER BY id DESC LIMIT ?",
            (int(limit),),
        )
    else:
        rows = await conn.execute_fetchall(
            "SELECT * FROM integration_device_logs WHERE device_id = ? ORDER BY id DESC LIMIT ?",
            (int(device_id), int(limit)),
        )
    return [_row(r) for r in rows]
