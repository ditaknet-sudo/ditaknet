"""Public push ingest API for Device Integration adapters."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request

from ditaknet.device_integration import store
from ditaknet.device_integration.ingest import DeviceIntegrationError, ingest_raw

router = APIRouter(prefix="/device-integration", tags=["device-integration"])


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    if request.client and request.client.host:
        return request.client.host[:64]
    return ""


async def _resolve_device(
    device_id: int | None = None,
    external_device_id: str | None = None,
) -> dict[str, Any]:
    device = None
    if device_id is not None:
        device = await store.get_device(int(device_id))
    elif external_device_id:
        device = await store.get_device_by_external_id(external_device_id)
    if not device:
        raise HTTPException(status_code=404, detail="Integration device not found")
    return device


def _check_auth(device: dict[str, Any], request: Request, api_key: str | None) -> None:
    secret = str(device.get("auth_secret") or "")
    if not secret:
        return
    header_key = api_key or request.headers.get("x-device-password") or request.headers.get("x-api-key") or ""
    auth = request.headers.get("authorization") or ""
    bearer = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    provided = header_key or bearer
    if provided != secret:
        raise HTTPException(status_code=401, detail="Invalid device password / API key")


@router.post("/push/{device_id}")
async def push_by_id(
    device_id: int,
    request: Request,
    x_api_key: str | None = Header(default=None),
):
    device = await _resolve_device(device_id=device_id)
    _check_auth(device, request, x_api_key)
    body = await request.body()
    content_type = (request.headers.get("content-type") or "").lower()
    payload: Any
    if "json" in content_type:
        try:
            payload = await request.json()
        except Exception:
            payload = body
    else:
        payload = body
    try:
        events = await ingest_raw(device, payload, source_ip=_client_ip(request))
    except DeviceIntegrationError as exc:
        raise HTTPException(status_code=400, detail={"error": exc.code, "message": exc.message}) from exc
    return {"ok": True, "accepted": len(events), "events": events}


@router.post("/push/by-device-id/{external_device_id}")
async def push_by_external_id(
    external_device_id: str,
    request: Request,
    x_api_key: str | None = Header(default=None),
):
    device = await _resolve_device(external_device_id=external_device_id)
    _check_auth(device, request, x_api_key)
    body = await request.body()
    try:
        payload = await request.json()
    except Exception:
        payload = body
    try:
        events = await ingest_raw(device, payload, source_ip=_client_ip(request))
    except DeviceIntegrationError as exc:
        raise HTTPException(status_code=400, detail={"error": exc.code, "message": exc.message}) from exc
    return {"ok": True, "accepted": len(events), "events": events}


@router.get("/adapters")
async def list_adapters():
    from ditaknet.device_integration.registry import adapter_registry

    return {"adapters": adapter_registry.list_adapters()}
