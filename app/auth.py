import sqlite3
from typing import Any

from fastapi import Depends, HTTPException, Request

from .db import get_db
from .services import get_user


def get_current_user(request: Request, db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any] | None:
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    user = get_user(db, user_id)
    if not user or not user["is_active"]:
        request.session.clear()
        return None
    return user


def require_user(request: Request, user: dict[str, Any] | None = Depends(get_current_user)) -> dict[str, Any]:
    if not user:
        raise HTTPException(status_code=401, detail="Přihlaste se")
    if user["must_change_password"] and request.url.path not in {"/account/password", "/logout"}:
        raise HTTPException(status_code=303, headers={"Location": "/account/password"})
    return user


def require_admin(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    if "admin" not in user["roles"]:
        raise HTTPException(status_code=403, detail="Vyžadována role administrátora")
    return user


def require_tester(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    if "tester" not in user["roles"]:
        raise HTTPException(status_code=403, detail="Vyžadována role testera")
    return user


def require_report_access(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    if not ({"admin", "viewer"} & set(user["roles"])):
        raise HTTPException(status_code=403, detail="Export je určen administrátorovi a dohledu")
    return user
