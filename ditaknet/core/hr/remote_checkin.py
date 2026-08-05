"""Secure remote App check-in links and events for remote employees."""

from __future__ import annotations

import asyncio
import json
import secrets
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from ditaknet import database as db
from ditaknet.core.employee_presence import create_privacy_audit_log, upsert_employee_presence
from ditaknet.core.hr.access import enforce_hr_access
from ditaknet.core.licensing import hash_secret

EVENT_TYPES = {"check_in", "check_out"}
TOKEN_BYTES = 32
DUPLICATE_WINDOW_SECONDS = 60
RATE_LIMIT_WINDOW_SECONDS = 60
RATE_LIMIT_MAX_REQUESTS = 30
MAX_METADATA_BYTES = 8_192

_rate_lock = asyncio.Lock()
_rate_buckets: dict[str, list[float]] = {}


class RemoteCheckinError(ValueError):
    """Domain error with a stable machine-readable code."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _row(row: Any) -> dict[str, Any]:
    return dict(row)


def generate_raw_token() -> str:
    return secrets.token_urlsafe(TOKEN_BYTES)


def hash_checkin_token(raw_token: str) -> str:
    return hash_secret(raw_token)


def _public_status(link: dict[str, Any] | None) -> str:
    if not link:
        return "missing"
    if link.get("revoked_at"):
        return "revoked"
    if not int(link.get("enabled") or 0):
        return "disabled"
    expires_at = link.get("expires_at")
    if expires_at:
        try:
            exp = datetime.fromisoformat(str(expires_at).replace("Z", "+00:00"))
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=UTC)
            if exp <= datetime.now(UTC):
                return "expired"
        except ValueError:
            pass
    return "active"


def sanitize_link(link: dict[str, Any] | None, *, include_token: str | None = None) -> dict[str, Any] | None:
    if not link:
        return None
    payload = {
        "id": link["id"],
        "employee_id": link["employee_id"],
        "device_name": link.get("device_name") or "Mobile App",
        "device_identifier": link.get("device_identifier") or "",
        "enabled": bool(int(link.get("enabled") or 0)),
        "status": _public_status(link),
        "created_at": link.get("created_at"),
        "updated_at": link.get("updated_at"),
        "last_used_at": link.get("last_used_at"),
        "expires_at": link.get("expires_at"),
        "revoked_at": link.get("revoked_at"),
        "created_by_user_id": link.get("created_by_user_id") or "",
        "last_ip": link.get("last_ip") or "",
        "last_user_agent": (link.get("last_user_agent") or "")[:120],
        "has_token": True,
    }
    if include_token:
        payload["token"] = include_token
        payload["app_checkin_path"] = f"/app/check-in/{include_token}"
    return payload


async def _enforce_rate_limit(*, token_hash: str, ip: str) -> None:
    now = time.monotonic()
    keys = [f"ip:{ip or 'unknown'}", f"token:{token_hash[:16]}:{ip or 'unknown'}"]
    async with _rate_lock:
        for key in keys:
            stamps = [ts for ts in _rate_buckets.get(key, []) if now - ts < RATE_LIMIT_WINDOW_SECONDS]
            if len(stamps) >= RATE_LIMIT_MAX_REQUESTS:
                _rate_buckets[key] = stamps
                raise RemoteCheckinError("rate_limited", "Too many requests. Try again later.")
            stamps.append(now)
            _rate_buckets[key] = stamps


async def get_active_link_for_employee(employee_id: int) -> dict[str, Any] | None:
    conn = await db.get_db()
    rows = await conn.execute_fetchall(
        """
        SELECT * FROM employee_remote_links
        WHERE employee_id = ?
        ORDER BY
          CASE WHEN revoked_at IS NULL THEN 0 ELSE 1 END,
          created_at DESC
        LIMIT 1
        """,
        (employee_id,),
    )
    return _row(rows[0]) if rows else None


async def get_link_by_id(link_id: int) -> dict[str, Any] | None:
    conn = await db.get_db()
    rows = await conn.execute_fetchall(
        "SELECT * FROM employee_remote_links WHERE id = ?",
        (link_id,),
    )
    return _row(rows[0]) if rows else None


async def resolve_token(raw_token: str, *, require_active: bool = True) -> dict[str, Any] | None:
    clean = str(raw_token or "").strip()
    if len(clean) < 24:
        return None
    token_hash = hash_checkin_token(clean)
    conn = await db.get_db()
    rows = await conn.execute_fetchall(
        """
        SELECT l.*,
               e.full_name,
               e.work_mode,
               e.employment_status,
               e.status AS employee_status,
               e.department_id,
               d.name AS department_name
        FROM employee_remote_links l
        JOIN employees e ON e.id = l.employee_id
        LEFT JOIN departments d ON d.id = e.department_id
        WHERE l.token_hash = ?
        LIMIT 1
        """,
        (token_hash,),
    )
    if not rows:
        return None
    link = _row(rows[0])
    if require_active:
        if _public_status(link) != "active":
            return None
        employment = str(link.get("employment_status") or link.get("employee_status") or "").lower()
        if employment and employment != "active":
            return None
        if str(link.get("work_mode") or "onsite").lower() != "remote":
            return None
    return link


async def generate_link(
    employee_id: int,
    *,
    actor: str = "system",
    device_name: str = "Mobile App",
    device_identifier: str = "",
    expires_at: str | None = None,
    ip_address: str = "",
) -> dict[str, Any]:
    await enforce_hr_access()
    conn = await db.get_db()
    employees = await conn.execute_fetchall(
        "SELECT id, work_mode, COALESCE(employment_status, status) AS employment_status FROM employees WHERE id = ?",
        (employee_id,),
    )
    if not employees:
        raise RemoteCheckinError("not_found", "Employee not found")
    employee = _row(employees[0])
    if str(employee.get("work_mode") or "onsite").lower() != "remote":
        raise RemoteCheckinError("not_remote", "App links are only available for remote employees")
    if str(employee.get("employment_status") or "").lower() != "active":
        raise RemoteCheckinError("inactive", "Employee is not active")

    # Revoke any previous active links for this employee.
    now = _now()
    await conn.execute(
        """
        UPDATE employee_remote_links
        SET enabled = 0, revoked_at = COALESCE(revoked_at, ?), updated_at = ?
        WHERE employee_id = ? AND revoked_at IS NULL
        """,
        (now, now, employee_id),
    )
    # Clear legacy plaintext token column.
    await conn.execute(
        "UPDATE employees SET app_checkin_token = '', updated_at = ? WHERE id = ?",
        (now, employee_id),
    )

    raw_token = generate_raw_token()
    token_hash = hash_checkin_token(raw_token)
    cursor = await conn.execute(
        """
        INSERT INTO employee_remote_links
          (employee_id, token_hash, device_name, device_identifier, enabled,
           created_at, updated_at, expires_at, created_by_user_id)
        VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?)
        """,
        (
            employee_id,
            token_hash,
            (device_name or "Mobile App").strip()[:120],
            (device_identifier or "").strip()[:255],
            now,
            now,
            expires_at,
            actor,
        ),
    )
    await conn.commit()
    link = await get_link_by_id(int(cursor.lastrowid))
    await create_privacy_audit_log(
        actor_user_id=actor,
        action="remote_link_generated",
        target_employee_id=employee_id,
        details=f"link_id={cursor.lastrowid}",
    )
    await db.create_audit_log(
        "remote_checkin.link_generated",
        actor=actor,
        resource="employee_remote_link",
        resource_id=cursor.lastrowid,
        detail=f"employee_id={employee_id}",
        ip_address=ip_address,
    )
    return sanitize_link(link, include_token=raw_token) or {}


async def rotate_link(
    employee_id: int,
    *,
    actor: str = "system",
    ip_address: str = "",
) -> dict[str, Any]:
    result = await generate_link(employee_id, actor=actor, ip_address=ip_address)
    await create_privacy_audit_log(
        actor_user_id=actor,
        action="remote_link_rotated",
        target_employee_id=employee_id,
        details=f"link_id={result.get('id')}",
    )
    await db.create_audit_log(
        "remote_checkin.link_rotated",
        actor=actor,
        resource="employee_remote_link",
        resource_id=result.get("id"),
        detail=f"employee_id={employee_id}",
        ip_address=ip_address,
    )
    return result


async def set_link_enabled(
    employee_id: int,
    *,
    enabled: bool,
    actor: str = "system",
    ip_address: str = "",
) -> dict[str, Any]:
    await enforce_hr_access()
    link = await get_active_link_for_employee(employee_id)
    if not link or link.get("revoked_at"):
        raise RemoteCheckinError("not_found", "No remote link found")
    now = _now()
    conn = await db.get_db()
    await conn.execute(
        "UPDATE employee_remote_links SET enabled = ?, updated_at = ? WHERE id = ?",
        (1 if enabled else 0, now, link["id"]),
    )
    await conn.commit()
    action = "remote_link_enabled" if enabled else "remote_link_disabled"
    await create_privacy_audit_log(
        actor_user_id=actor,
        action=action,
        target_employee_id=employee_id,
        details=f"link_id={link['id']}",
    )
    await db.create_audit_log(
        f"remote_checkin.link_{'enabled' if enabled else 'disabled'}",
        actor=actor,
        resource="employee_remote_link",
        resource_id=link["id"],
        detail=f"employee_id={employee_id}",
        ip_address=ip_address,
    )
    updated = await get_link_by_id(int(link["id"]))
    return sanitize_link(updated) or {}


async def revoke_link(
    employee_id: int,
    *,
    actor: str = "system",
    ip_address: str = "",
) -> dict[str, Any]:
    await enforce_hr_access()
    link = await get_active_link_for_employee(employee_id)
    if not link:
        raise RemoteCheckinError("not_found", "No remote link found")
    now = _now()
    conn = await db.get_db()
    await conn.execute(
        """
        UPDATE employee_remote_links
        SET enabled = 0, revoked_at = ?, updated_at = ?
        WHERE employee_id = ? AND revoked_at IS NULL
        """,
        (now, now, employee_id),
    )
    await conn.execute(
        "UPDATE employees SET app_checkin_token = '', updated_at = ? WHERE id = ?",
        (now, employee_id),
    )
    await conn.commit()
    await create_privacy_audit_log(
        actor_user_id=actor,
        action="remote_link_revoked",
        target_employee_id=employee_id,
        details=f"link_id={link['id']}",
    )
    await db.create_audit_log(
        "remote_checkin.link_revoked",
        actor=actor,
        resource="employee_remote_link",
        resource_id=link["id"],
        detail=f"employee_id={employee_id}",
        ip_address=ip_address,
    )
    updated = await get_link_by_id(int(link["id"]))
    return sanitize_link(updated) or {}


async def get_employee_remote_summary(employee_id: int) -> dict[str, Any]:
    await enforce_hr_access()
    link = await get_active_link_for_employee(employee_id)
    events = await list_events(employee_id, limit=20)
    last_in = next((e for e in events if e["event_type"] == "check_in"), None)
    last_out = next((e for e in events if e["event_type"] == "check_out"), None)
    current = "out"
    if last_in and (not last_out or str(last_in["event_time_server"]) >= str(last_out["event_time_server"])):
        current = "in"
    return {
        "link": sanitize_link(link),
        "current_status": current,
        "last_check_in": last_in,
        "last_check_out": last_out,
        "events": events,
    }


async def list_events(employee_id: int, *, limit: int = 50) -> list[dict[str, Any]]:
    conn = await db.get_db()
    rows = await conn.execute_fetchall(
        """
        SELECT id, employee_id, remote_link_id, office_id, event_type,
               event_time_client, event_time_server, latitude, longitude,
               location_accuracy, public_ip, local_ip, user_agent,
               device_platform, browser_language, timezone, network_type,
               battery_level, online_status, metadata_json, created_at
        FROM employee_remote_checkin_events
        WHERE employee_id = ?
        ORDER BY event_time_server DESC
        LIMIT ?
        """,
        (employee_id, max(1, min(limit, 500))),
    )
    results = []
    for row in rows:
        item = _row(row)
        try:
            item["metadata"] = json.loads(item.pop("metadata_json") or "{}")
        except json.JSONDecodeError:
            item["metadata"] = {}
            item.pop("metadata_json", None)
        results.append(item)
    return results


async def public_status_for_token(raw_token: str, *, ip: str = "") -> dict[str, Any]:
    token_hash = hash_checkin_token(str(raw_token or "").strip() or "invalid")
    await _enforce_rate_limit(token_hash=token_hash, ip=ip)
    link = await resolve_token(raw_token, require_active=False)
    if not link:
        raise RemoteCheckinError("invalid_token", "Invalid or unknown check-in link")
    status = _public_status(link)
    if status != "active":
        raise RemoteCheckinError(status, f"Check-in link is {status}")
    employment = str(link.get("employment_status") or link.get("employee_status") or "").lower()
    if employment != "active":
        raise RemoteCheckinError("inactive", "Employee is not active")
    if str(link.get("work_mode") or "").lower() != "remote":
        raise RemoteCheckinError("not_remote", "Employee is not configured for remote work")

    events = await list_events(int(link["employee_id"]), limit=5)
    last_in = next((e for e in events if e["event_type"] == "check_in"), None)
    last_out = next((e for e in events if e["event_type"] == "check_out"), None)
    current = "out"
    last_event = events[0] if events else None
    if last_in and (not last_out or str(last_in["event_time_server"]) >= str(last_out["event_time_server"])):
        current = "in"
    return {
        "valid": True,
        "employee": {
            "id": int(link["employee_id"]),
            "full_name": link.get("full_name"),
            "department_name": link.get("department_name") or "",
            "work_mode": "remote",
        },
        "link": {
            "id": int(link["id"]),
            "device_name": link.get("device_name"),
            "status": status,
            "last_used_at": link.get("last_used_at"),
        },
        "current_status": current,
        "last_event": last_event,
        "last_check_in_at": last_in["event_time_server"] if last_in else None,
        "last_check_out_at": last_out["event_time_server"] if last_out else None,
    }


def _coerce_optional_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:  # NaN
        return None
    return number


async def record_event(
    raw_token: str,
    *,
    event_type: str,
    event_time_client: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    location_accuracy: float | None = None,
    local_ip: str = "",
    user_agent: str = "",
    device_platform: str = "",
    browser_language: str = "",
    timezone: str = "",
    network_type: str = "",
    battery_level: float | None = None,
    online_status: bool | None = None,
    metadata: dict[str, Any] | None = None,
    public_ip: str = "",
) -> dict[str, Any]:
    if event_type not in EVENT_TYPES:
        raise RemoteCheckinError("invalid_event", "event_type must be check_in or check_out")

    clean_token = str(raw_token or "").strip()
    token_hash = hash_checkin_token(clean_token or "invalid")
    await _enforce_rate_limit(token_hash=token_hash, ip=public_ip)

    link = await resolve_token(clean_token, require_active=True)
    if not link:
        raise RemoteCheckinError("invalid_token", "Invalid, revoked, or disabled check-in link")

    employee_id = int(link["employee_id"])
    link_id = int(link["id"])
    server_now = _now()
    meta = metadata if isinstance(metadata, dict) else {}
    encoded_meta = json.dumps(meta, ensure_ascii=True, separators=(",", ":"))
    if len(encoded_meta.encode("utf-8")) > MAX_METADATA_BYTES:
        raise RemoteCheckinError("payload_too_large", "Metadata payload is too large")

    conn = await db.get_db()
    cutoff = (datetime.now(UTC) - timedelta(seconds=DUPLICATE_WINDOW_SECONDS)).isoformat()
    duplicates = await conn.execute_fetchall(
        """
        SELECT id, event_type, event_time_server, created_at
        FROM employee_remote_checkin_events
        WHERE employee_id = ?
          AND remote_link_id = ?
          AND event_type = ?
          AND event_time_server >= ?
        ORDER BY event_time_server DESC
        LIMIT 1
        """,
        (employee_id, link_id, event_type, cutoff),
    )
    if duplicates:
        existing = _row(duplicates[0])
        existing["metadata"] = meta
        existing["duplicate"] = True
        return existing

    cursor = await conn.execute(
        """
        INSERT INTO employee_remote_checkin_events
          (employee_id, remote_link_id, office_id, event_type, event_time_client,
           event_time_server, latitude, longitude, location_accuracy, public_ip,
           local_ip, user_agent, device_platform, browser_language, timezone,
           network_type, battery_level, online_status, metadata_json, created_at)
        VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            employee_id,
            link_id,
            event_type,
            event_time_client,
            server_now,
            _coerce_optional_float(latitude),
            _coerce_optional_float(longitude),
            _coerce_optional_float(location_accuracy),
            (public_ip or "")[:64],
            (local_ip or "")[:64],
            (user_agent or "")[:500],
            (device_platform or "")[:120],
            (browser_language or "")[:40],
            (timezone or "")[:80],
            (network_type or "")[:40],
            _coerce_optional_float(battery_level),
            None if online_status is None else int(bool(online_status)),
            encoded_meta,
            server_now,
        ),
    )
    await conn.execute(
        """
        UPDATE employee_remote_links
        SET last_used_at = ?, last_ip = ?, last_user_agent = ?, updated_at = ?
        WHERE id = ?
        """,
        (server_now, (public_ip or "")[:64], (user_agent or "")[:500], server_now, link_id),
    )
    await conn.commit()

    # Bridge into attendance + presence for HR dashboards.
    try:
        from ditaknet.core.hr.attendance import calculate_attendance_day, record_presence_event

        attendance_type = "manual_check_in" if event_type == "check_in" else "manual_check_out"
        await record_presence_event(
            employee_id=employee_id,
            event_type=attendance_type,
            event_time=server_now,
            source="app",
            confidence="high",
            ip=public_ip or "",
        )
        await calculate_attendance_day(employee_id, datetime.now(UTC).date())
    except Exception:
        pass

    try:
        await upsert_employee_presence(
            employee_id=employee_id,
            status="remote" if event_type == "check_in" else "offline",
            connection_type="manual",
            confidence="high",
            source="app_checkin",
            current_ip=public_ip or "",
            notes="App check-in" if event_type == "check_in" else "App check-out",
        )
    except Exception:
        pass

    await create_privacy_audit_log(
        actor_user_id=f"employee:{employee_id}",
        action=f"remote_{event_type}",
        target_employee_id=employee_id,
        details=f"link_id={link_id}",
    )

    rows = await conn.execute_fetchall(
        "SELECT * FROM employee_remote_checkin_events WHERE id = ?",
        (cursor.lastrowid,),
    )
    event = _row(rows[0])
    try:
        event["metadata"] = json.loads(event.pop("metadata_json") or "{}")
    except json.JSONDecodeError:
        event["metadata"] = {}
        event.pop("metadata_json", None)
    event["duplicate"] = False
    return event
