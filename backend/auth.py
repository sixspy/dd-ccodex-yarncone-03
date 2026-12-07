from __future__ import annotations

import secrets
from typing import Any

from fastapi import HTTPException, Request, Response

from backend.config import LOGIN_PASS, LOGIN_USER, SESSION_COOKIE
from backend.db import row_to_dict, session

_sessions: dict[str, dict[str, Any]] = {}

READONLY_USERS: dict[str, tuple[str, str]] = {
    "viewer01": ("viewer01", "只读巡检"),
}


def ensure_seed_user() -> None:
    with session() as conn:
        row = conn.execute("SELECT id FROM users WHERE username=?", (LOGIN_USER,)).fetchone()
        if not row:
            conn.execute(
                "INSERT INTO users(username,password,display_name,role) VALUES(?,?,?,?)",
                (LOGIN_USER, LOGIN_PASS, "络筒一线", "operator"),
            )
        for username, (password, display_name) in READONLY_USERS.items():
            row = conn.execute(
                "SELECT id FROM users WHERE username=?", (username,)
            ).fetchone()
            if row:
                conn.execute("UPDATE users SET role='readonly' WHERE username=?", (username,))
            else:
                conn.execute(
                    "INSERT INTO users(username,password,display_name,role) VALUES(?,?,?,?)",
                    (username, password, display_name, "readonly"),
                )


def login(username: str, password: str, response: Response) -> dict[str, Any]:
    with session() as conn:
        row = conn.execute(
            "SELECT username, display_name, role FROM users WHERE username=? AND password=?",
            (username, password),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=401, detail="账号或口令不符")
    token = secrets.token_urlsafe(24)
    user = {
        "username": row["username"],
        "display_name": row["display_name"],
        "role": row["role"],
    }
    _sessions[token] = user
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="lax")
    return {"ok": True, "display_name": user["display_name"], "role": user["role"]}


def logout(response: Response) -> dict[str, bool]:
    response.delete_cookie(SESSION_COOKIE)
    return {"ok": True}


def current_user(request: Request) -> dict[str, Any]:
    token = request.cookies.get(SESSION_COOKIE)
    if not token or token not in _sessions:
        raise HTTPException(status_code=401, detail="请先登录")
    return _sessions[token]


def require_user(request: Request) -> dict[str, Any]:
    return current_user(request)


def require_operator(request: Request) -> dict[str, Any]:
    """记米、开染程等写操作：只读账号一律拒绝（403）。"""
    user = current_user(request)
    if user.get("role") != "operator":
        raise HTTPException(status_code=403, detail="只读账号无权记米")
    return user
