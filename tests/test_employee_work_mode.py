"""Tests for employee work_mode."""

from __future__ import annotations

import asyncio
from pathlib import Path

from ditaknet import database as db
from ditaknet.core.hr import employees as emp


def test_remote_employee_gets_secure_link(tmp_path: Path) -> None:
    database_path = tmp_path / "work-mode-remote.db"

    async def exercise() -> None:
        await db.close_db()
        try:
            await db.init_db(str(database_path))
            created = await emp.create_employee(full_name="Remote Worker", work_mode="remote")
            assert created["work_mode"] == "remote"
            link = created.get("remote_link")
            assert link and link.get("token")
            assert not created.get("app_checkin_token")
            by_token = await emp.get_employee_by_checkin_token(link["token"])
            assert by_token is not None
            assert by_token["id"] == created["id"]
        finally:
            await db.close_db()

    asyncio.run(exercise())


def test_onsite_employee_has_no_token_by_default(tmp_path: Path) -> None:
    database_path = tmp_path / "work-mode-onsite.db"

    async def exercise() -> None:
        await db.close_db()
        try:
            await db.init_db(str(database_path))
            created = await emp.create_employee(full_name="Office Worker", work_mode="onsite")
            assert created["work_mode"] == "onsite"
            assert not created.get("app_checkin_token")
            assert not created.get("remote_link")
        finally:
            await db.close_db()

    asyncio.run(exercise())


def test_switch_to_remote_creates_secure_link(tmp_path: Path) -> None:
    database_path = tmp_path / "work-mode-switch.db"

    async def exercise() -> None:
        await db.close_db()
        try:
            await db.init_db(str(database_path))
            created = await emp.create_employee(full_name="Switcher", work_mode="onsite")
            updated = await emp.update_employee(created["id"], work_mode="remote")
            assert updated["work_mode"] == "remote"
            assert updated.get("remote_link", {}).get("token")
        finally:
            await db.close_db()

    asyncio.run(exercise())
