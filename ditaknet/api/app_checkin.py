"""Public App check-in API (token-authenticated, no login)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from ditaknet.core.hr import remote_checkin as remote

router = APIRouter(prefix="/app", tags=["app-checkin"])


class CheckInEventPayload(BaseModel):
    event_type: str = Field(..., pattern="^(check_in|check_out)$")
    event_time_client: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    location_accuracy: float | None = None
    local_ip: str = Field("", max_length=64)
    device_platform: str = Field("", max_length=120)
    browser_language: str = Field("", max_length=40)
    timezone: str = Field("", max_length=80)
    network_type: str = Field("", max_length=40)
    battery_level: float | None = None
    online_status: bool | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("metadata")
    @classmethod
    def _limit_metadata(cls, value: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(value, dict):
            raise ValueError("metadata must be an object")
        if len(value) > 40:
            raise ValueError("metadata has too many keys")
        return value


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    if request.client and request.client.host:
        return request.client.host[:64]
    return ""


def _http_error(exc: remote.RemoteCheckinError) -> HTTPException:
    status = 429 if exc.code == "rate_limited" else 400
    if exc.code in {"invalid_token", "revoked", "disabled", "expired", "missing"}:
        status = 404
    return HTTPException(
        status_code=status,
        detail={"error": exc.code, "message": exc.message},
    )


@router.get("/check-in/{token}")
async def api_app_checkin_status(token: str, request: Request):
    try:
        return await remote.public_status_for_token(token, ip=_client_ip(request))
    except remote.RemoteCheckinError as exc:
        raise _http_error(exc) from exc


@router.post("/check-in/{token}/event")
async def api_app_checkin_event(token: str, payload: CheckInEventPayload, request: Request):
    try:
        event = await remote.record_event(
            token,
            event_type=payload.event_type,
            event_time_client=payload.event_time_client,
            latitude=payload.latitude,
            longitude=payload.longitude,
            location_accuracy=payload.location_accuracy,
            local_ip=payload.local_ip,
            user_agent=request.headers.get("user-agent", "")[:500],
            device_platform=payload.device_platform,
            browser_language=payload.browser_language,
            timezone=payload.timezone,
            network_type=payload.network_type,
            battery_level=payload.battery_level,
            online_status=payload.online_status,
            metadata=payload.metadata,
            public_ip=_client_ip(request),
        )
    except remote.RemoteCheckinError as exc:
        raise _http_error(exc) from exc
    return {"ok": True, "event": event, "duplicate": bool(event.get("duplicate"))}
