"""First-run setup wizard — guided flow without blocking license request forms."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from ditaknet import database as db
from ditaknet.core.licensing import LicenseLimitError, license_service
from ditaknet.core.setup_state import (
    SETUP_STEPS,
    complete_setup,
    get_setup_scan_id,
    get_setup_step,
    get_setup_subnet,
    get_setup_vlan,
    save_admin_credentials,
    save_default_language,
    save_imported_count,
    save_monitoring_use_case,
    save_setup_scan_id,
    save_setup_subnet,
    save_system_name,
    set_setup_step,
)
from ditaknet.core.packages import use_cases_payload
from ditaknet.core.system_about import localize_public_url
from ditaknet.config import settings
from ditaknet.discovery.scheduler import discovery_scheduler
from ditaknet.discovery.subnet import (
    detect_container_subnets,
    detect_local_subnets,
    is_cgnat_subnet,
    normalize_subnets,
    reject_container_scan_targets,
    suggest_setup_subnet,
)
from ditaknet.i18n import language_label, supported_languages, translate
from ditaknet.security import AuthenticatedUser, hash_password, validate_password_strength, verify_web_csrf
from ditaknet.web.routes import render_template

router = APIRouter(include_in_schema=False, dependencies=[Depends(verify_web_csrf)])

STEPS = list(SETUP_STEPS)
LANGUAGE_LABELS = {code: language_label(code) for code in supported_languages()}


def _parse_subnet_input(raw: str) -> list[str]:
    """Split free-form CIDR input on commas, semicolons, or whitespace."""
    parts: list[str] = []
    for chunk in raw.replace(",", " ").replace(";", " ").split():
        value = chunk.strip()
        if value:
            parts.append(value)
    return parts


def _license_error_message(exc: Exception, lang: str) -> str:
    if isinstance(exc, LicenseLimitError) and exc.error_key:
        return translate(exc.error_key, lang, **exc.params)
    return str(exc)


def _ctx(request: Request, **extra):
    lang = request.session.get("lang", "en")
    step = extra.get("step") or "language"
    try:
        idx = STEPS.index(step)
    except ValueError:
        idx = 0
    base = {
        "lang": lang,
        "t": (lambda k, *a, **kw: (lambda _t: (a[0] if a and (_t == k or not _t) else _t))(translate(k, lang, **kw))),
        "languages": supported_languages(),
        "language_labels": LANGUAGE_LABELS,
        "step": step,
        "step_num": idx + 1,
        "step_total": len(STEPS),
        "documentation_url": localize_public_url(settings.app_documentation_url, lang),
        "support_url": localize_public_url(settings.app_support_url, lang),
        "contact_url": localize_public_url(settings.app_contact_url, lang),
        "community_url": localize_public_url(settings.app_community_url, lang),
        "demo_url": settings.app_demo_url.strip(),
        "support_email": settings.app_support_email.strip(),
        "info_email": settings.app_info_email.strip(),
        "author_website": settings.app_author_website.strip(),
    }
    base.update(extra)
    return base


async def _guard_setup(request: Request):
    if await db.is_setup_complete():
        return RedirectResponse(url="/dashboard", status_code=303)
    return None


@router.get("/setup", response_class=HTMLResponse)
async def setup_start(request: Request):
    if redirect := await _guard_setup(request):
        return redirect
    step = await get_setup_step()
    if step == "language":
        return render_template(
            request, "setup/index.html", _ctx(request, step="language")
        )
    return RedirectResponse(url=f"/setup/{step}", status_code=303)


@router.get("/setup/language", response_class=HTMLResponse)
async def setup_language_get(request: Request):
    if redirect := await _guard_setup(request):
        return redirect
    return render_template(request, "setup/index.html", _ctx(request, step="language"))


@router.post("/setup/language")
async def setup_language_post(request: Request, language: str = Form("en")):
    if language in supported_languages():
        request.session["lang"] = language
        await save_default_language(language)
    await set_setup_step("purpose")
    return RedirectResponse(url="/setup/purpose", status_code=303)


@router.get("/setup/purpose", response_class=HTMLResponse)
async def setup_purpose_get(request: Request):
    if redirect := await _guard_setup(request):
        return redirect
    return render_template(
        request,
        "setup/purpose.html",
        _ctx(request, step="purpose", use_cases=use_cases_payload()),
    )


@router.post("/setup/purpose")
async def setup_purpose_post(
    request: Request, use_case: str = Form("home_small_office")
):
    if use_case in {u["id"] for u in use_cases_payload()}:
        await save_monitoring_use_case(use_case)
    await set_setup_step("admin")
    return RedirectResponse(url="/setup/admin", status_code=303)


@router.get("/setup/package", response_class=HTMLResponse)
@router.get("/setup/packages", response_class=HTMLResponse)
@router.get("/setup/package/detail", response_class=HTMLResponse)
@router.get("/setup/activate", response_class=HTMLResponse)
@router.get("/setup/license", response_class=HTMLResponse)
@router.get("/setup/license/activate", response_class=HTMLResponse)
@router.post("/setup/package")
@router.post("/setup/packages")
@router.post("/setup/activate")
@router.post("/setup/license")
@router.post("/setup/license/activate")
async def retired_license_setup_step(request: Request):
    if await db.is_setup_complete():
        return RedirectResponse(url="/license", status_code=303)
    await set_setup_step("admin")
    return RedirectResponse(url="/setup/admin", status_code=303)


@router.get("/setup/admin", response_class=HTMLResponse)
async def setup_admin_get(request: Request):
    if redirect := await _guard_setup(request):
        return redirect
    return render_template(request, "setup/admin.html", _ctx(request, step="admin"))


@router.post("/setup/admin")
async def setup_admin_post(
    request: Request,
    password: str = Form(...),
    password_confirm: str = Form(...),
    system_name: str = Form("DitakNet"),
):
    lang = request.session.get("lang", "en")
    if password != password_confirm:
        return render_template(
            request,
            "setup/admin.html",
            _ctx(
                request,
                step="admin",
                error=translate("setup.error.password_mismatch", lang),
            ),
            status_code=400,
        )
    strength_errors = validate_password_strength(password)
    if strength_errors:
        return render_template(
            request,
            "setup/admin.html",
            _ctx(
                request,
                step="admin",
                error="; ".join(strength_errors),
            ),
            status_code=400,
        )
    # First-run owner account is always "admin" (username field is read-only in UI).
    created = await save_admin_credentials("admin", hash_password(password))
    await save_system_name(system_name.strip() or "DitakNet")
    request.session.clear()
    request.session["user"] = {
        "id": created.get("id"),
        "username": created.get("username"),
        "role": created.get("role") or "super_admin",
        "is_active": True,
        "is_superadmin": True,
        "explicit_permissions": [],
        "permissions": [],
        "session_version": int(created.get("session_version") or 0),
        "must_change_password": False,
    }
    request.session["role"] = "super_admin"
    request.session["session_version"] = int(created.get("session_version") or 0)
    request.session["is_superadmin"] = True
    await set_setup_step("subnet")
    return RedirectResponse(url="/setup/subnet", status_code=303)


@router.get("/setup/network", response_class=HTMLResponse)
@router.post("/setup/network")
async def setup_network_retired(request: Request):
    """Legacy planning step removed — user enters CIDRs on /setup/subnet."""
    if redirect := await _guard_setup(request):
        return redirect
    await set_setup_step("subnet")
    return RedirectResponse(url="/setup/subnet", status_code=303)


@router.get("/setup/subnet", response_class=HTMLResponse)
async def setup_subnet_get(request: Request):
    if redirect := await _guard_setup(request):
        return redirect
    local_subnets = detect_local_subnets()
    selected = await get_setup_subnet() or suggest_setup_subnet(local_subnets)
    return render_template(
        request,
        "setup/subnet.html",
        _ctx(
            request,
            step="subnet",
            local_subnets=local_subnets,
            container_subnets=detect_container_subnets(),
            selected_subnet=selected,
            selected_vlan=await get_setup_vlan(),
        ),
    )


@router.post("/setup/subnet")
async def setup_subnet_post(
    request: Request,
    action: str = Form("scan"),
    subnets: str = Form(""),
    vlan_id: str = Form(""),
):
    lang = request.session.get("lang", "en")
    local_subnets = detect_local_subnets()
    container_subnets = detect_container_subnets()
    vlan = str(vlan_id or "").strip()

    if action == "skip":
        await set_setup_step("finish")
        return RedirectResponse(url="/setup/finish", status_code=303)

    subnet_list = _parse_subnet_input(subnets)
    if not subnet_list:
        return render_template(
            request,
            "setup/subnet.html",
            _ctx(
                request,
                step="subnet",
                local_subnets=local_subnets,
                container_subnets=container_subnets,
                selected_subnet=subnets,
                selected_vlan=vlan,
                error=translate("setup.subnet.required", lang),
            ),
            status_code=400,
        )

    try:
        normalized = reject_container_scan_targets(subnet_list)
        if not normalized:
            raise ValueError(translate("setup.subnet.required", lang))
        if any(is_cgnat_subnet(item) for item in normalized):
            raise ValueError(translate("setup.subnet.cgnat_warning", lang))
        await license_service.enforce_discovery_scan(normalized)
        await save_setup_subnet(normalized[0], vlan_id=vlan)
        scan = await db.create_discovery_scan("quick", json.dumps(normalized))
        await save_setup_scan_id(scan["id"])
        request.session["setup_scan_id"] = scan["id"]
        await discovery_scheduler.start_scan(scan["id"], normalized, "quick")
        await set_setup_step("discovery")
        return RedirectResponse(url="/setup/discovery", status_code=303)
    except (ValueError, LicenseLimitError, RuntimeError) as exc:
        return render_template(
            request,
            "setup/subnet.html",
            _ctx(
                request,
                step="subnet",
                local_subnets=local_subnets,
                container_subnets=container_subnets,
                selected_subnet=subnets.strip(),
                selected_vlan=vlan,
                error=_license_error_message(exc, lang),
            ),
            status_code=400,
        )


@router.get("/setup/discovery", response_class=HTMLResponse)
async def setup_discovery_get(request: Request):
    if redirect := await _guard_setup(request):
        return redirect
    scan_id = await get_setup_scan_id() or request.session.get("setup_scan_id")
    scan = None
    progress = {"percent": 0, "scanned": 0, "total": 0, "found": 0}
    if scan_id:
        scan = await db.get_discovery_scan(int(scan_id))
        progress = discovery_scheduler.get_progress(int(scan_id))
        if scan:
            progress = {
                "percent": int(
                    scan.get("progress_percent") or progress.get("percent") or 0
                ),
                "scanned": int(
                    scan.get("scanned_hosts") or progress.get("scanned") or 0
                ),
                "total": int(scan.get("total_hosts") or progress.get("total") or 0),
                "found": int(scan.get("found_count") or progress.get("found") or 0),
                "status": scan.get("status") or "pending",
            }
    if not scan_id:
        return RedirectResponse(url="/setup/subnet", status_code=303)
    return render_template(
        request,
        "setup/discovery.html",
        _ctx(request, step="discovery", scan=scan, scan_id=scan_id, progress=progress),
    )


@router.get("/setup/discovery/progress")
async def setup_discovery_progress(request: Request):
    scan_id = await get_setup_scan_id() or request.session.get("setup_scan_id")
    if not scan_id:
        return JSONResponse({"error": "no_scan"}, status_code=404)
    scan = await db.get_discovery_scan(int(scan_id))
    live = discovery_scheduler.get_progress(int(scan_id))
    if not scan:
        return JSONResponse({"error": "not_found"}, status_code=404)
    return {
        "status": scan.get("status"),
        "percent": int(scan.get("progress_percent") or live.get("percent") or 0),
        "scanned": int(scan.get("scanned_hosts") or live.get("scanned") or 0),
        "total": int(scan.get("total_hosts") or live.get("total") or 0),
        "found": int(scan.get("found_count") or live.get("found") or 0),
        "current_ip": live.get("current_ip") or "",
    }


@router.post("/setup/discovery")
async def setup_discovery_post(request: Request, action: str = Form("continue")):
    if action == "skip":
        await set_setup_step("finish")
        return RedirectResponse(url="/setup/finish", status_code=303)
    scan_id = await get_setup_scan_id() or request.session.get("setup_scan_id")
    devices = []
    if scan_id:
        devices = await db.list_discovered_devices(scan_id=int(scan_id))
    if devices:
        await set_setup_step("import")
        return RedirectResponse(url="/setup/import", status_code=303)
    await set_setup_step("finish")
    return RedirectResponse(url="/setup/finish", status_code=303)


@router.get("/setup/import", response_class=HTMLResponse)
async def setup_import_get(request: Request):
    if redirect := await _guard_setup(request):
        return redirect
    scan_id = await get_setup_scan_id() or request.session.get("setup_scan_id")
    devices = await db.list_discovered_devices(scan_id=int(scan_id)) if scan_id else []
    if not devices:
        return RedirectResponse(url="/setup/finish", status_code=303)
    return render_template(
        request,
        "setup/import.html",
        _ctx(request, step="import", devices=devices, scan_id=scan_id),
    )


@router.post("/setup/import")
async def setup_import_post(
    request: Request,
    device_ids: list[int] = Form(default=[]),
    action: str = Form("import"),
):
    if action == "skip":
        await set_setup_step("finish")
        return RedirectResponse(url="/setup/finish", status_code=303)

    from ditaknet.api.discovery import ImportRequest, import_devices

    user = AuthenticatedUser(
        username=request.session.get("user", "admin"), role="admin"
    )
    if device_ids:
        await import_devices(
            ImportRequest(device_ids=device_ids, create_checks=True), user
        )
        await save_imported_count(len(device_ids))
    await set_setup_step("finish")
    return RedirectResponse(url="/setup/finish", status_code=303)


@router.get("/setup/finish", response_class=HTMLResponse)
async def setup_finish_get(request: Request):
    if redirect := await _guard_setup(request):
        return redirect
    scan_id = await get_setup_scan_id() or request.session.get("setup_scan_id")
    devices = []
    if scan_id:
        devices = await db.list_discovered_devices(scan_id=int(scan_id))
    system_name = await db.get_app_setting("system_name") or "DitakNet"
    imported = await db.list_hosts()
    return render_template(
        request,
        "setup/finish.html",
        _ctx(
            request,
            step="finish",
            devices=devices,
            imported_count=len(imported),
            system_name=system_name,
            license=await license_service.status(),
            subnet=await get_setup_subnet(),
        ),
    )


@router.post("/setup/finish")
async def setup_finish_post(request: Request):
    await complete_setup()
    return RedirectResponse(url="/dashboard", status_code=303)


# Legacy routes — redirect to the new flow
@router.get("/setup/system", response_class=HTMLResponse)
async def setup_system_legacy(request: Request):
    return RedirectResponse(url="/setup/subnet", status_code=303)


@router.post("/setup/system")
async def setup_system_legacy_post(request: Request):
    return RedirectResponse(url="/setup/subnet", status_code=303)


@router.get("/setup/notifications", response_class=HTMLResponse)
async def setup_notifications_legacy(request: Request):
    return RedirectResponse(url="/setup/subnet", status_code=303)


@router.post("/setup/notifications")
async def setup_notifications_legacy_post(request: Request):
    return RedirectResponse(url="/setup/subnet", status_code=303)


@router.get("/setup/restore", response_class=HTMLResponse)
async def setup_restore_get(request: Request):
    if redirect := await _guard_setup(request):
        return redirect
    return render_template(request, "setup/restore.html", _ctx(request, step="restore"))


@router.post("/setup/restore")
async def setup_restore_post(request: Request):
    if redirect := await _guard_setup(request):
        return redirect
    lang = request.session.get("lang", "en")
    return render_template(
        request,
        "setup/restore.html",
        _ctx(
            request,
            step="restore",
            error=translate("backups.offline_restore_notice", lang),
        ),
        status_code=409,
    )


@router.get("/support/license-request", response_class=HTMLResponse)
async def support_license_request(request: Request):
    if await db.is_setup_complete():
        return RedirectResponse(url="/license", status_code=303)
    return RedirectResponse(url="/setup/admin", status_code=303)
