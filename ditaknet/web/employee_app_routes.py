"""Public mobile App check-in pages for remote employees."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from ditaknet.i18n import translate
from ditaknet.security import ensure_csrf_token, verify_web_csrf
from ditaknet.web.routes import render_template

router = APIRouter(include_in_schema=False, dependencies=[Depends(verify_web_csrf)])


def _ctx(request: Request, **extra):
    lang = request.session.get("lang", "en")
    base = {
        "lang": lang,
        "t": (lambda k, *a, **kw: (lambda _t: (a[0] if a and (_t == k or not _t) else _t))(translate(k, lang, **kw))),
        "csrf_token": ensure_csrf_token(request),
    }
    base.update(extra)
    return base


@router.get("/app/check-in/{token}", response_class=HTMLResponse)
async def app_checkin_page(token: str, request: Request):
    from ditaknet.core.hr import remote_checkin as remote

    link = await remote.resolve_token(token, require_active=True)
    if not link:
        return render_template(
            request,
            "hr/app_checkin.html",
            _ctx(request, token=token, error="invalid"),
            status_code=404,
        )
    return render_template(
        request,
        "hr/app_checkin.html",
        _ctx(request, token=token, error=""),
    )
