"""Admin UI for Device Integration Server at /settings/devices."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ditaknet.core.hr import offices as office_service
from ditaknet.device_integration import store
from ditaknet.device_integration.ingest import test_device_connection
from ditaknet.device_integration.registry import adapter_registry
from ditaknet.device_integration.service import device_integration_service
from ditaknet.i18n import translate
from ditaknet.security import require_web_permissions, verify_web_csrf
from ditaknet.web.routes import render_template

router = APIRouter(include_in_schema=False, dependencies=[Depends(verify_web_csrf)])


def _t(request: Request):
    lang = request.session.get("lang", "en")
    return (
        lang,
        (lambda k, *a, **kw: (lambda _tr: (a[0] if a and (_tr == k or not _tr) else _tr))(translate(k, lang, **kw))),
    )


def _parse_mapping(text: str, default: Any) -> str:
    raw = (text or "").strip()
    if not raw:
        return json.dumps(default)
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON mapping: {exc}") from exc
    return json.dumps(parsed)


def _form_to_fields(
    *,
    name: str,
    host: str,
    transport: str,
    listen_port: str,
    external_device_id: str,
    auth_secret: str,
    company: str,
    office_id: str,
    device_model: str,
    adapter_key: str,
    mode: str,
    connection_timeout_seconds: str,
    retry_interval_seconds: str,
    timezone: str,
    event_mapping_json: str,
    auth_type_mapping_json: str,
    employee_id_mapping_json: str,
    custom_field_mapping_json: str,
    ip_whitelist_json: str,
    enabled: str | None,
    raw_packet_capture: str | None,
) -> dict[str, Any]:
    return {
        "name": name,
        "host": host,
        "transport": transport,
        "listen_port": int(listen_port or 0),
        "external_device_id": external_device_id,
        "auth_secret": auth_secret,
        "company": company,
        "office_id": office_id,
        "device_model": device_model,
        "adapter_key": adapter_key,
        "mode": mode,
        "connection_timeout_seconds": int(connection_timeout_seconds or 5),
        "retry_interval_seconds": int(retry_interval_seconds or 30),
        "timezone": timezone or "UTC",
        "event_mapping_json": _parse_mapping(event_mapping_json, {}),
        "auth_type_mapping_json": _parse_mapping(auth_type_mapping_json, {}),
        "employee_id_mapping_json": _parse_mapping(employee_id_mapping_json, {}),
        "custom_field_mapping_json": _parse_mapping(custom_field_mapping_json, {}),
        "ip_whitelist_json": _parse_mapping(ip_whitelist_json, []),
        "enabled": enabled in {"1", "true", "on", "yes"},
        "raw_packet_capture": raw_packet_capture in {"1", "true", "on", "yes"},
    }


async def _page_context(request: Request, **extra: Any) -> dict[str, Any]:
    lang, t = _t(request)
    offices = []
    try:
        offices = await office_service.list_offices(status="active")
    except Exception:
        offices = []
    return {
        "lang": lang,
        "t": t,
        "active": "devices",
        "adapters": adapter_registry.list_adapters(),
        "offices": offices,
        "transports": ["http", "https", "tcp", "udp"],
        "modes": ["push", "polling"],
        **extra,
    }


@router.get("/settings/devices", response_class=HTMLResponse)
async def devices_list(
    request: Request,
    _user: str = Depends(require_web_permissions("settings.view")),
):
    devices = await store.list_devices()
    return render_template(
        request,
        "settings/devices.html",
        await _page_context(request, devices=devices, message=request.query_params.get("msg"), error=request.query_params.get("error")),
    )


@router.get("/settings/devices/new", response_class=HTMLResponse)
async def devices_new_get(
    request: Request,
    _user: str = Depends(require_web_permissions("settings.edit")),
):
    return render_template(
        request,
        "settings/device_form.html",
        await _page_context(request, device=None, error=None),
    )


@router.post("/settings/devices/new")
async def devices_new_post(
    request: Request,
    name: str = Form(...),
    host: str = Form(""),
    transport: str = Form("http"),
    listen_port: str = Form("0"),
    external_device_id: str = Form(""),
    auth_secret: str = Form(""),
    company: str = Form(""),
    office_id: str = Form(""),
    device_model: str = Form(""),
    adapter_key: str = Form("generic_http"),
    mode: str = Form("push"),
    connection_timeout_seconds: str = Form("5"),
    retry_interval_seconds: str = Form("30"),
    timezone: str = Form("UTC"),
    event_mapping_json: str = Form("{}"),
    auth_type_mapping_json: str = Form("{}"),
    employee_id_mapping_json: str = Form("{}"),
    custom_field_mapping_json: str = Form("{}"),
    ip_whitelist_json: str = Form("[]"),
    enabled: str | None = Form(None),
    raw_packet_capture: str | None = Form(None),
    _user: str = Depends(require_web_permissions("settings.edit")),
):
    try:
        fields = _form_to_fields(
            name=name,
            host=host,
            transport=transport,
            listen_port=listen_port,
            external_device_id=external_device_id,
            auth_secret=auth_secret,
            company=company,
            office_id=office_id,
            device_model=device_model,
            adapter_key=adapter_key,
            mode=mode,
            connection_timeout_seconds=connection_timeout_seconds,
            retry_interval_seconds=retry_interval_seconds,
            timezone=timezone,
            event_mapping_json=event_mapping_json,
            auth_type_mapping_json=auth_type_mapping_json,
            employee_id_mapping_json=employee_id_mapping_json,
            custom_field_mapping_json=custom_field_mapping_json,
            ip_whitelist_json=ip_whitelist_json,
            enabled=enabled,
            raw_packet_capture=raw_packet_capture,
        )
        device = await store.create_device(fields)
        await store.add_log(int(device["id"]), "info", "Device created")
        await device_integration_service.reload_listeners()
    except ValueError as exc:
        return render_template(
            request,
            "settings/device_form.html",
            await _page_context(request, device=None, error=str(exc)),
        )
    return RedirectResponse(url="/settings/devices?msg=created", status_code=303)


@router.get("/settings/devices/{device_id}/edit", response_class=HTMLResponse)
async def devices_edit_get(
    device_id: int,
    request: Request,
    _user: str = Depends(require_web_permissions("settings.edit")),
):
    device = await store.get_device(device_id)
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")
    return render_template(
        request,
        "settings/device_form.html",
        await _page_context(request, device=device, error=None),
    )


@router.post("/settings/devices/{device_id}/edit")
async def devices_edit_post(
    device_id: int,
    request: Request,
    name: str = Form(...),
    host: str = Form(""),
    transport: str = Form("http"),
    listen_port: str = Form("0"),
    external_device_id: str = Form(""),
    auth_secret: str = Form(""),
    company: str = Form(""),
    office_id: str = Form(""),
    device_model: str = Form(""),
    adapter_key: str = Form("generic_http"),
    mode: str = Form("push"),
    connection_timeout_seconds: str = Form("5"),
    retry_interval_seconds: str = Form("30"),
    timezone: str = Form("UTC"),
    event_mapping_json: str = Form("{}"),
    auth_type_mapping_json: str = Form("{}"),
    employee_id_mapping_json: str = Form("{}"),
    custom_field_mapping_json: str = Form("{}"),
    ip_whitelist_json: str = Form("[]"),
    enabled: str | None = Form(None),
    raw_packet_capture: str | None = Form(None),
    _user: str = Depends(require_web_permissions("settings.edit")),
):
    device = await store.get_device(device_id)
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")
    try:
        fields = _form_to_fields(
            name=name,
            host=host,
            transport=transport,
            listen_port=listen_port,
            external_device_id=external_device_id,
            auth_secret=auth_secret,
            company=company,
            office_id=office_id,
            device_model=device_model,
            adapter_key=adapter_key,
            mode=mode,
            connection_timeout_seconds=connection_timeout_seconds,
            retry_interval_seconds=retry_interval_seconds,
            timezone=timezone,
            event_mapping_json=event_mapping_json,
            auth_type_mapping_json=auth_type_mapping_json,
            employee_id_mapping_json=employee_id_mapping_json,
            custom_field_mapping_json=custom_field_mapping_json,
            ip_whitelist_json=ip_whitelist_json,
            enabled=enabled,
            raw_packet_capture=raw_packet_capture,
        )
        # Keep previous secret if form left blank intentionally? Require explicit value; blank clears.
        await store.update_device(device_id, fields)
        await store.add_log(device_id, "info", "Device updated")
        await device_integration_service.reload_listeners()
    except ValueError as exc:
        return render_template(
            request,
            "settings/device_form.html",
            await _page_context(request, device=device, error=str(exc)),
        )
    return RedirectResponse(url="/settings/devices?msg=updated", status_code=303)


@router.post("/settings/devices/{device_id}/delete")
async def devices_delete(
    device_id: int,
    _user: str = Depends(require_web_permissions("settings.edit")),
):
    await store.delete_device(device_id)
    await device_integration_service.reload_listeners()
    return RedirectResponse(url="/settings/devices?msg=deleted", status_code=303)


@router.post("/settings/devices/{device_id}/enable")
async def devices_enable(
    device_id: int,
    _user: str = Depends(require_web_permissions("settings.edit")),
):
    await store.set_device_enabled(device_id, True)
    await device_integration_service.reload_listeners()
    return RedirectResponse(url="/settings/devices?msg=enabled", status_code=303)


@router.post("/settings/devices/{device_id}/disable")
async def devices_disable(
    device_id: int,
    _user: str = Depends(require_web_permissions("settings.edit")),
):
    await store.set_device_enabled(device_id, False)
    await device_integration_service.reload_listeners()
    return RedirectResponse(url="/settings/devices?msg=disabled", status_code=303)


@router.post("/settings/devices/{device_id}/test")
async def devices_test(
    device_id: int,
    _user: str = Depends(require_web_permissions("settings.edit")),
):
    device = await store.get_device(device_id)
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")
    result = await test_device_connection(device)
    msg = "test_ok" if result.get("ok") else "test_fail"
    return RedirectResponse(url=f"/settings/devices?msg={msg}", status_code=303)


@router.get("/settings/devices/{device_id}/logs", response_class=HTMLResponse)
async def devices_logs(
    device_id: int,
    request: Request,
    _user: str = Depends(require_web_permissions("settings.view")),
):
    device = await store.get_device(device_id)
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")
    logs = await store.list_logs(device_id, limit=200)
    events = await store.list_events(device_id, limit=50)
    return render_template(
        request,
        "settings/device_logs.html",
        await _page_context(request, device=device, logs=logs, events=events),
    )
