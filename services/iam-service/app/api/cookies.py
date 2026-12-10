from __future__ import annotations

from typing import Any, Literal, cast

from fastapi import Response

from app.core.config import Settings


def _cookie_kwargs(settings: Settings) -> dict[str, Any]:
    return {
        "httponly": True,
        "secure": settings.cookie_secure,
        "samesite": settings.cookie_samesite,
        "path": settings.cookie_path,
        "max_age": settings.refresh_token_ttl_seconds,
    }


def set_refresh_cookie(response: Response, raw_token: str, settings: Settings) -> None:
    kwargs = _cookie_kwargs(settings)
    response.set_cookie(settings.refresh_cookie_name, raw_token, **kwargs)


def set_csrf_cookie(response: Response, raw_token: str, settings: Settings) -> None:
    kwargs = _cookie_kwargs(settings)
    kwargs["httponly"] = False
    response.set_cookie(settings.csrf_cookie_name, raw_token, **kwargs)


def clear_auth_cookies(response: Response, settings: Settings) -> None:
    samesite = cast(Literal["lax", "strict", "none"], settings.cookie_samesite)
    response.delete_cookie(
        settings.refresh_cookie_name,
        path=settings.cookie_path,
        secure=settings.cookie_secure,
        samesite=samesite,
        httponly=True,
    )
    response.delete_cookie(
        settings.csrf_cookie_name,
        path=settings.cookie_path,
        secure=settings.cookie_secure,
        samesite=samesite,
        httponly=False,
    )


def clear_shadow_auth_cookies(response: Response, settings: Settings) -> None:
    """删掉 cookie_path 各级上级路径（/、/api、/api/v1）下的同名 Cookie：那是别的来源写进来的。"""

    samesite = cast(Literal["lax", "strict", "none"], settings.cookie_samesite)
    parts = [part for part in settings.cookie_path.split("/") if part]
    paths = ["/"] + ["/" + "/".join(parts[:index]) for index in range(1, len(parts))]
    for path in paths:
        for name in (settings.refresh_cookie_name, settings.csrf_cookie_name):
            response.delete_cookie(name, path=path, secure=settings.cookie_secure, samesite=samesite)
