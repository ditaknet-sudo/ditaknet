"""Admin-only password recovery via the configured Telegram bot chat."""

from __future__ import annotations

import json
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from loguru import logger

from ditaknet import database as db
from ditaknet.core.runtime_settings import get_telegram_config, telegram_enabled
from ditaknet.notifications.telegram import TelegramNotifier
from ditaknet.security import (
    hash_password,
    is_admin_login_role,
    validate_password_strength,
    verify_password,
)

OTP_LENGTH = 6
OTP_TTL_MINUTES = 10
OTP_MAX_ATTEMPTS = 5
OTP_REQUEST_COOLDOWN_SECONDS = 60
TOKEN_SETTING_KEY = "password_recovery_token"


class PasswordRecoveryError(ValueError):
    """Raised when a recovery request/reset cannot proceed."""


def _now() -> datetime:
    return datetime.now(UTC)


def _hash_code(code: str) -> str:
    return hash_password(code)


def _generate_code() -> str:
    upper = 10**OTP_LENGTH
    return f"{secrets.randbelow(upper):0{OTP_LENGTH}d}"


async def _load_token() -> dict[str, Any] | None:
    raw = await db.get_app_setting(TOKEN_SETTING_KEY)
    if not raw:
        return None
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


async def _save_token(payload: dict[str, Any] | None) -> None:
    if payload is None:
        await db.set_app_setting(TOKEN_SETTING_KEY, "")
        return
    await db.set_app_setting(TOKEN_SETTING_KEY, json.dumps(payload))


def _is_expired(payload: dict[str, Any]) -> bool:
    expires_at = str(payload.get("expires_at") or "")
    if not expires_at:
        return True
    try:
        until = datetime.fromisoformat(expires_at)
        if until.tzinfo is None:
            until = until.replace(tzinfo=UTC)
        return _now() >= until
    except ValueError:
        return True


async def recovery_availability(username: str | None = None) -> dict[str, Any]:
    enabled = await telegram_enabled()
    account = await db.get_user_by_username(username) if username else None
    admin_ok = is_admin_login_role(account) if account else False
    return {
        "telegram_configured": enabled,
        "admin_recovery_available": bool(enabled and admin_ok),
        "selected_is_admin": admin_ok,
        "otp_ttl_minutes": OTP_TTL_MINUTES,
    }


async def request_password_reset(
    *,
    username: str,
    ip_address: str = "",
) -> dict[str, Any]:
    clean_username = str(username or "").strip()
    if not clean_username:
        raise PasswordRecoveryError("Select an account first.")

    account = await db.get_user_by_username(clean_username)
    if not account or not account.get("is_active"):
        raise PasswordRecoveryError("Account not found.")
    if not is_admin_login_role(account):
        raise PasswordRecoveryError(
            "Telegram password recovery is available only for admin accounts."
        )
    if not await telegram_enabled():
        raise PasswordRecoveryError(
            "Connect the DitakNet Telegram bot before using password recovery."
        )

    existing = await _load_token()
    if existing and not _is_expired(existing):
        created_at = str(existing.get("created_at") or "")
        try:
            created = datetime.fromisoformat(created_at)
            if created.tzinfo is None:
                created = created.replace(tzinfo=UTC)
            elapsed = (_now() - created).total_seconds()
            if elapsed < OTP_REQUEST_COOLDOWN_SECONDS:
                wait_for = int(OTP_REQUEST_COOLDOWN_SECONDS - elapsed)
                raise PasswordRecoveryError(
                    f"Please wait {wait_for} seconds before requesting another code."
                )
        except ValueError:
            pass

    code = _generate_code()
    expires_at = _now() + timedelta(minutes=OTP_TTL_MINUTES)
    payload = {
        "username": clean_username,
        "user_id": int(account["id"]),
        "code_hash": _hash_code(code),
        "attempts": 0,
        "created_at": _now().isoformat(),
        "expires_at": expires_at.isoformat(),
        "ip_address": ip_address or "",
    }
    await _save_token(payload)

    token, chat_id = await get_telegram_config()
    notifier = TelegramNotifier(bot_token=token, chat_id=chat_id)
    sent = await notifier.send(
        subject="DitakNet password recovery",
        message=(
            f"Password reset code for admin account '{clean_username}': {code}\n"
            f"This code expires in {OTP_TTL_MINUTES} minutes.\n"
            "If you did not request this, ignore the message."
        ),
        severity="warning",
    )
    if not sent:
        await _save_token(None)
        raise PasswordRecoveryError("Could not send the Telegram recovery code.")

    try:
        await db.create_audit_log(
            "user.password_recovery_requested",
            actor=clean_username,
            resource="user",
            resource_id=account["id"],
            detail="telegram_otp",
            ip_address=ip_address,
        )
    except Exception as exc:
        logger.warning("Failed to audit password recovery request: {}", exc)

    return {
        "ok": True,
        "username": clean_username,
        "expires_in_seconds": OTP_TTL_MINUTES * 60,
        "message": "A confirmation code was sent to the configured Telegram chat.",
    }


async def reset_password_with_code(
    *,
    username: str,
    code: str,
    new_password: str,
    ip_address: str = "",
) -> dict[str, Any]:
    clean_username = str(username or "").strip()
    clean_code = str(code or "").strip()
    if not clean_username or not clean_code:
        raise PasswordRecoveryError("Username and confirmation code are required.")

    strength_errors = validate_password_strength(new_password)
    if strength_errors:
        raise PasswordRecoveryError("; ".join(strength_errors))

    payload = await _load_token()
    if not payload or _is_expired(payload):
        await _save_token(None)
        raise PasswordRecoveryError("Recovery code expired. Request a new one.")

    if str(payload.get("username") or "").lower() != clean_username.lower():
        raise PasswordRecoveryError("Recovery code does not match the selected account.")

    attempts = int(payload.get("attempts") or 0)
    if attempts >= OTP_MAX_ATTEMPTS:
        await _save_token(None)
        raise PasswordRecoveryError("Too many invalid codes. Request a new one.")

    if not verify_password(clean_code, str(payload.get("code_hash") or "")):
        payload["attempts"] = attempts + 1
        await _save_token(payload)
        remaining = OTP_MAX_ATTEMPTS - int(payload["attempts"])
        raise PasswordRecoveryError(
            f"Invalid confirmation code. {remaining} attempt(s) remaining."
        )

    account = await db.get_user_by_username(clean_username)
    if not account or not account.get("is_active") or not is_admin_login_role(account):
        await _save_token(None)
        raise PasswordRecoveryError("Account is no longer eligible for recovery.")

    updated = await db.update_user_password(
        int(account["id"]),
        hash_password(new_password),
        must_change_password=False,
    )
    await db.revoke_user_sessions(int(account["id"]))
    await _save_token(None)

    try:
        await db.create_audit_log(
            "user.password_recovery_completed",
            actor=clean_username,
            resource="user",
            resource_id=account["id"],
            detail="telegram_otp",
            ip_address=ip_address,
        )
    except Exception as exc:
        logger.warning("Failed to audit password recovery completion: {}", exc)

    return {
        "ok": True,
        "username": clean_username,
        "user": updated or account,
        "message": "Password updated. Sign in with the new password.",
    }
