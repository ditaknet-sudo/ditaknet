"""Remote App check-in: hashed tokens, events, revoke/rotate."""

from __future__ import annotations

import asyncio
from pathlib import Path

from ditaknet import database as db
from ditaknet.core.hr import employees as emp
from ditaknet.core.hr import remote_checkin as remote
from ditaknet.core.licensing import hash_secret


def test_token_hashing_is_stable() -> None:
    token = remote.generate_raw_token()
    assert len(token) >= 32
    assert remote.hash_checkin_token(token) == hash_secret(token)
    assert remote.hash_checkin_token(token) != token


def test_remote_checkin_flow(tmp_path: Path) -> None:
    database_path = tmp_path / "remote-checkin.db"

    async def exercise() -> None:
        await db.close_db()
        try:
            await db.init_db(str(database_path))
            created = await emp.create_employee(full_name="Remote Worker", work_mode="remote")
            assert created["work_mode"] == "remote"
            link = created.get("remote_link") or await remote.generate_link(created["id"])
            raw = link["token"]
            assert raw
            assert "token_hash" not in link

            # Hash only in DB
            rows = await (await db.get_db()).execute_fetchall(
                "SELECT token_hash FROM employee_remote_links WHERE id = ?",
                (link["id"],),
            )
            assert rows[0]["token_hash"] == remote.hash_checkin_token(raw)

            status = await remote.public_status_for_token(raw, ip="127.0.0.1")
            assert status["valid"] is True
            assert status["employee"]["full_name"] == "Remote Worker"

            event = await remote.record_event(
                raw,
                event_type="check_in",
                public_ip="203.0.113.10",
                metadata={"geolocation_permission": "denied"},
            )
            assert event["event_type"] == "check_in"
            assert event["duplicate"] is False
            assert event["metadata"]["geolocation_permission"] == "denied"

            dup = await remote.record_event(raw, event_type="check_in", public_ip="203.0.113.10")
            assert dup["duplicate"] is True

            out = await remote.record_event(raw, event_type="check_out", public_ip="203.0.113.10")
            assert out["event_type"] == "check_out"

            # Rotate invalidates old token
            rotated = await remote.rotate_link(created["id"], actor="admin")
            new_raw = rotated["token"]
            assert new_raw != raw
            try:
                await remote.public_status_for_token(raw, ip="127.0.0.1")
                assert False, "old token should fail"
            except remote.RemoteCheckinError as exc:
                assert exc.code in {"invalid_token", "revoked"}

            ok = await remote.public_status_for_token(new_raw, ip="127.0.0.1")
            assert ok["valid"] is True

            # Revoke
            await remote.revoke_link(created["id"], actor="admin")
            try:
                await remote.public_status_for_token(new_raw, ip="127.0.0.1")
                assert False, "revoked token should fail"
            except remote.RemoteCheckinError as exc:
                assert exc.code in {"invalid_token", "revoked"}

            # Persistence across reopen
            await db.close_db()
            await db.init_db(str(database_path))
            events = await remote.list_events(created["id"], limit=10)
            assert any(e["event_type"] == "check_in" for e in events)
            assert any(e["event_type"] == "check_out" for e in events)
        finally:
            await db.close_db()

    asyncio.run(exercise())


def test_onsite_cannot_generate_link(tmp_path: Path) -> None:
    database_path = tmp_path / "onsite-checkin.db"

    async def exercise() -> None:
        await db.close_db()
        try:
            await db.init_db(str(database_path))
            created = await emp.create_employee(full_name="Office", work_mode="onsite")
            try:
                await remote.generate_link(created["id"])
                assert False, "onsite should not get link"
            except remote.RemoteCheckinError as exc:
                assert exc.code == "not_remote"
        finally:
            await db.close_db()

    asyncio.run(exercise())


def test_invalid_token_rejected(tmp_path: Path) -> None:
    database_path = tmp_path / "invalid-token.db"

    async def exercise() -> None:
        await db.close_db()
        try:
            await db.init_db(str(database_path))
            try:
                await remote.public_status_for_token("not-a-real-token-value-xxxxxx", ip="1.1.1.1")
                assert False
            except remote.RemoteCheckinError as exc:
                assert exc.code == "invalid_token"
        finally:
            await db.close_db()

    asyncio.run(exercise())


def test_disable_blocks_access(tmp_path: Path) -> None:
    database_path = tmp_path / "disable-link.db"

    async def exercise() -> None:
        await db.close_db()
        try:
            await db.init_db(str(database_path))
            created = await emp.create_employee(full_name="Temp Remote", work_mode="remote")
            link = created.get("remote_link") or await remote.generate_link(created["id"])
            raw = link["token"]
            await remote.set_link_enabled(created["id"], enabled=False, actor="admin")
            try:
                await remote.public_status_for_token(raw, ip="10.0.0.1")
                assert False
            except remote.RemoteCheckinError as exc:
                assert exc.code == "disabled"
            await remote.set_link_enabled(created["id"], enabled=True, actor="admin")
            status = await remote.public_status_for_token(raw, ip="10.0.0.1")
            assert status["valid"] is True
        finally:
            await db.close_db()

    asyncio.run(exercise())
