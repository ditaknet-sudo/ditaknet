"""Login selector and Telegram OTP password recovery tests."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from ditaknet import database as db
from ditaknet.core import password_recovery
from ditaknet.core.setup_state import save_admin_credentials
from ditaknet.security import hash_password, is_admin_login_role, verify_password


def test_verify_password_rejects_plaintext_and_env_style_secrets() -> None:
    assert verify_password("change-me", "change-me") is False
    assert verify_password("admin", "admin") is False


def test_is_admin_login_role_detects_admin_accounts() -> None:
    assert is_admin_login_role({"role": "admin", "is_superadmin": False}) is True
    assert is_admin_login_role({"role": "viewer", "is_superadmin": True}) is True
    assert is_admin_login_role({"role": "viewer", "is_superadmin": False}) is False


def test_save_admin_credentials_creates_users_table_account(tmp_path: Path) -> None:
    database_path = tmp_path / "login-admin.db"

    async def exercise() -> None:
        await db.close_db()
        try:
            await db.init_db(str(database_path))
            created = await save_admin_credentials("owner", hash_password("S3cure!Owner99"))
            accounts = await db.list_login_accounts()
            assert created["username"] == "owner"
            assert created["is_superadmin"] is True
            assert [row["username"] for row in accounts] == ["owner"]
            assert await db.count_users(active_only=True) == 1
        finally:
            await db.close_db()

    asyncio.run(exercise())


def test_list_login_accounts_excludes_inactive_users(tmp_path: Path) -> None:
    database_path = tmp_path / "login-list.db"

    async def exercise() -> None:
        await db.close_db()
        try:
            await db.init_db(str(database_path))
            await db.create_user(
                username="admin",
                password_hash=hash_password("S3cure!Admin99"),
                role="super_admin",
                is_superadmin=True,
                must_change_password=False,
            )
            await db.create_user(
                username="viewer",
                password_hash=hash_password("S3cure!Viewer99"),
                role="viewer",
                is_active=True,
                must_change_password=False,
            )
            inactive = await db.create_user(
                username="disabled",
                password_hash=hash_password("S3cure!Disabled99"),
                role="viewer",
                is_active=False,
                must_change_password=False,
            )
            await db.set_user_active(int(inactive["id"]), False)
            usernames = [row["username"] for row in await db.list_login_accounts()]
            assert usernames == ["admin", "viewer"]
        finally:
            await db.close_db()

    asyncio.run(exercise())


def test_password_recovery_rejects_non_admin_and_missing_telegram(tmp_path: Path) -> None:
    database_path = tmp_path / "recovery-non-admin.db"

    async def exercise() -> None:
        await db.close_db()
        try:
            await db.init_db(str(database_path))
            await db.create_user(
                username="viewer",
                password_hash=hash_password("S3cure!Viewer99"),
                role="viewer",
                must_change_password=False,
            )
            with pytest.raises(password_recovery.PasswordRecoveryError, match="only for admin"):
                await password_recovery.request_password_reset(username="viewer")

            await db.create_user(
                username="admin",
                password_hash=hash_password("S3cure!Admin99"),
                role="admin",
                must_change_password=False,
            )
            with patch(
                "ditaknet.core.password_recovery.telegram_enabled",
                AsyncMock(return_value=False),
            ):
                with pytest.raises(
                    password_recovery.PasswordRecoveryError, match="Telegram bot"
                ):
                    await password_recovery.request_password_reset(username="admin")
        finally:
            await db.close_db()

    asyncio.run(exercise())


def test_password_recovery_resets_admin_password_with_otp(tmp_path: Path) -> None:
    database_path = tmp_path / "recovery-otp.db"

    async def exercise() -> None:
        await db.close_db()
        try:
            await db.init_db(str(database_path))
            created = await db.create_user(
                username="admin",
                password_hash=hash_password("Old!Password99"),
                role="super_admin",
                is_superadmin=True,
                must_change_password=False,
            )
            with (
                patch(
                    "ditaknet.core.password_recovery.telegram_enabled",
                    AsyncMock(return_value=True),
                ),
                patch(
                    "ditaknet.core.password_recovery.get_telegram_config",
                    AsyncMock(return_value=("token", "123")),
                ),
                patch.object(
                    password_recovery.TelegramNotifier,
                    "send",
                    AsyncMock(return_value=True),
                ),
                patch(
                    "ditaknet.core.password_recovery._generate_code",
                    return_value="654321",
                ),
            ):
                requested = await password_recovery.request_password_reset(username="admin")
                assert requested["ok"] is True
                await password_recovery.reset_password_with_code(
                    username="admin",
                    code="654321",
                    new_password="New!Password99",
                )

            refreshed = await db.get_user_by_id(int(created["id"]))
            assert refreshed is not None
            assert verify_password("New!Password99", refreshed["password_hash"]) is True
            assert int(refreshed["session_version"]) >= 1
        finally:
            await db.close_db()

    asyncio.run(exercise())


def test_login_templates_use_username_selector() -> None:
    root = Path(__file__).resolve().parents[1]
    login = (root / "ditaknet" / "templates" / "login.html").read_text(encoding="utf-8")
    forgot = (root / "ditaknet" / "templates" / "login_forgot.html").read_text(
        encoding="utf-8"
    )
    reset = (root / "ditaknet" / "templates" / "login_reset.html").read_text(
        encoding="utf-8"
    )
    assert 'name="username"' in login
    assert "<select" in login
    assert "login.forgot_password" in login
    assert 'action="/login/forgot"' in forgot
    assert 'name="code"' in reset
