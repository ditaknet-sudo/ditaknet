"""Extended employee CRUD for the HR attendance module."""

from __future__ import annotations

from typing import Any

from ditaknet import database as db
from ditaknet.core.employee_presence import create_privacy_audit_log, list_employee_devices
from ditaknet.core.hr.access import enforce_hr_access

EMPLOYMENT_STATUSES = {"active", "inactive", "suspended"}
WORK_MODES = {"onsite", "remote"}


def _now() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat()


def _row(row: Any) -> dict[str, Any]:
    return dict(row)


def _normalize_work_mode(value: str | None) -> str:
    mode = str(value or "onsite").strip().lower()
    return mode if mode in WORK_MODES else "onsite"


async def create_employee(
    *,
    full_name: str,
    department_id: int | None = None,
    group_id: int | None = None,
    default_shift_id: int | None = None,
    position: str = "",
    email: str = "",
    phone: str = "",
    employee_code: str = "",
    employment_status: str = "active",
    hire_date: str = "",
    notes: str = "",
    work_mode: str = "onsite",
    privacy_notice_accepted: bool = False,
    actor: str = "system",
) -> dict[str, Any]:
    await enforce_hr_access()
    status = employment_status if employment_status in EMPLOYMENT_STATUSES else "active"
    mode = _normalize_work_mode(work_mode)
    conn = await db.get_db()
    cursor = await conn.execute(
        """INSERT INTO employees
           (full_name, department, position, email, phone, employee_code, status,
            privacy_notice_accepted, department_id, group_id, default_shift_id,
            employment_status, hire_date, notes, work_mode, app_checkin_token, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            full_name.strip(),
            "",
            position.strip(),
            email.strip(),
            phone.strip(),
            employee_code.strip(),
            "active" if status == "active" else "inactive",
            int(privacy_notice_accepted),
            department_id,
            group_id,
            default_shift_id,
            status,
            hire_date.strip() or None,
            notes.strip(),
            mode,
            "",
            _now(),
        ),
    )
    await conn.commit()
    employee_id = int(cursor.lastrowid)
    await create_privacy_audit_log(
        actor_user_id=actor,
        action="employee_created",
        target_employee_id=employee_id,
        details=full_name.strip(),
    )
    if mode == "remote":
        try:
            from ditaknet.core.hr import remote_checkin as remote

            link = await remote.generate_link(employee_id, actor=actor)
            employee = await get_employee(employee_id)
            if employee is not None:
                employee["remote_link"] = link
            return employee or {}
        except Exception:
            pass
    return await get_employee(employee_id) or {}


async def get_employee(employee_id: int) -> dict[str, Any] | None:
    await enforce_hr_access()
    conn = await db.get_db()
    rows = await conn.execute_fetchall(
        """
        SELECT e.*,
               d.name AS department_name,
               g.name AS group_name,
               o.name AS default_office_name,
               o.code AS default_office_code
        FROM employees e
        LEFT JOIN departments d ON d.id = e.department_id
        LEFT JOIN employee_groups g ON g.id = e.group_id
        LEFT JOIN offices o ON o.id = e.default_office_id
        WHERE e.id = ?
        """,
        (employee_id,),
    )
    return _row(rows[0]) if rows else None


async def get_employee_by_checkin_token(token: str) -> dict[str, Any] | None:
    """Resolve employee from a raw App check-in token (hash lookup)."""
    from ditaknet.core.hr import remote_checkin as remote

    link = await remote.resolve_token(token, require_active=True)
    if not link:
        return None
    return {
        "id": int(link["employee_id"]),
        "full_name": link.get("full_name"),
        "department_name": link.get("department_name") or "",
        "work_mode": "remote",
        "remote_link_id": int(link["id"]),
    }


async def list_employees(
    *,
    search: str = "",
    department_id: int | None = None,
    group_id: int | None = None,
    employment_status: str = "",
    work_mode: str = "",
    department_ids: list[int] | None = None,
) -> list[dict[str, Any]]:
    await enforce_hr_access()
    conn = await db.get_db()
    conditions: list[str] = []
    params: list[Any] = []
    if search:
        conditions.append("(e.full_name LIKE ? OR e.email LIKE ? OR e.employee_code LIKE ?)")
        value = f"%{search}%"
        params.extend([value, value, value])
    if department_id is not None:
        conditions.append("e.department_id = ?")
        params.append(department_id)
    if group_id is not None:
        conditions.append("e.group_id = ?")
        params.append(group_id)
    if employment_status:
        conditions.append("COALESCE(e.employment_status, e.status) = ?")
        params.append(employment_status)
    if work_mode and work_mode in WORK_MODES:
        conditions.append("COALESCE(e.work_mode, 'onsite') = ?")
        params.append(work_mode)
    if department_ids is not None:
        if not department_ids:
            return []
        placeholders = ",".join("?" for _ in department_ids)
        conditions.append(f"e.department_id IN ({placeholders})")
        params.extend(department_ids)
    query = """
        SELECT e.*,
               d.name AS department_name,
               g.name AS group_name,
               o.name AS default_office_name,
               o.code AS default_office_code,
               (SELECT COUNT(*) FROM employee_devices ed WHERE ed.employee_id = e.id) AS device_count
        FROM employees e
        LEFT JOIN departments d ON d.id = e.department_id
        LEFT JOIN employee_groups g ON g.id = e.group_id
        LEFT JOIN offices o ON o.id = e.default_office_id
    """
    if conditions:
        query += " WHERE " + " AND ".join(conditions)
    query += " ORDER BY e.full_name"
    rows = await conn.execute_fetchall(query, params)
    return [_row(r) for r in rows]


async def update_employee(employee_id: int, *, actor: str = "system", **fields: Any) -> dict[str, Any] | None:
    await enforce_hr_access()
    allowed = (
        "full_name",
        "department_id",
        "group_id",
        "default_shift_id",
        "position",
        "email",
        "phone",
        "employee_code",
        "employment_status",
        "hire_date",
        "notes",
        "privacy_notice_accepted",
        "work_mode",
    )
    sets: list[str] = []
    values: list[Any] = []
    switched_to_remote = False
    for key in allowed:
        if key in fields and fields[key] is not None:
            value = fields[key]
            if key == "privacy_notice_accepted":
                value = int(bool(value))
            if key == "employment_status":
                if value not in EMPLOYMENT_STATUSES:
                    value = "active"
                sets.append("status = ?")
                values.append("active" if value == "active" else "inactive")
            if key == "work_mode":
                value = _normalize_work_mode(str(value))
                switched_to_remote = value == "remote"
            sets.append(f"{key} = ?")
            values.append(value)
    if not sets:
        return await get_employee(employee_id)

    sets.append("updated_at = ?")
    values.extend([_now(), employee_id])
    conn = await db.get_db()
    await conn.execute(f"UPDATE employees SET {', '.join(sets)} WHERE id = ?", values)
    await conn.commit()
    await create_privacy_audit_log(
        actor_user_id=actor,
        action="employee_updated",
        target_employee_id=employee_id,
        details=",".join(sets),
    )
    employee = await get_employee(employee_id)
    if switched_to_remote and employee:
        from ditaknet.core.hr import remote_checkin as remote

        existing = await remote.get_active_link_for_employee(employee_id)
        if not existing or existing.get("revoked_at") or not int(existing.get("enabled") or 0):
            try:
                link = await remote.generate_link(employee_id, actor=actor)
                employee["remote_link"] = link
            except Exception:
                pass
    return employee


async def rotate_app_checkin_token(employee_id: int, *, actor: str = "system") -> dict[str, Any] | None:
    from ditaknet.core.hr import remote_checkin as remote

    await enforce_hr_access()
    employee = await get_employee(employee_id)
    if not employee:
        return None
    if str(employee.get("work_mode") or "onsite").lower() != "remote":
        await update_employee(employee_id, actor=actor, work_mode="remote")
    link = await remote.rotate_link(employee_id, actor=actor)
    employee = await get_employee(employee_id)
    if employee is not None:
        employee["remote_link"] = link
        employee["app_checkin_token"] = link.get("token", "")
    return employee


async def get_employee_with_devices(employee_id: int) -> dict[str, Any] | None:
    employee = await get_employee(employee_id)
    if not employee:
        return None
    employee["devices"] = await list_employee_devices(employee_id)
    if str(employee.get("work_mode") or "onsite").lower() == "remote":
        try:
            from ditaknet.core.hr import remote_checkin as remote

            employee["remote_checkin"] = await remote.get_employee_remote_summary(employee_id)
        except Exception:
            employee["remote_checkin"] = None
    return employee
