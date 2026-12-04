"""Authentication and role-based authorisation dependencies."""
from __future__ import annotations

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pymongo.database import Database

from app.core.security import decode_access_token
from app.database import collections as C
from app.database.mongo import get_db
from app.utils.common import oid

bearer = HTTPBearer(auto_error=False)


def _unauthorized(msg: str = "Not authenticated") -> HTTPException:
    return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=msg, headers={"WWW-Authenticate": "Bearer"})


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer), db: Database = Depends(get_db)
) -> dict:
    if creds is None or creds.scheme.lower() != "bearer":
        raise _unauthorized()
    try:
        payload = decode_access_token(creds.credentials)
    except jwt.ExpiredSignatureError:
        raise _unauthorized("Session expired, please log in again") from None
    except jwt.PyJWTError:
        raise _unauthorized("Invalid token") from None
    user = db[C.USERS].find_one({"_id": oid(payload.get("sub"), "User")})
    if not user or not user.get("is_active", True):
        raise _unauthorized("Account not found or deactivated")
    return user


def require_roles(*roles: str):
    def _dep(user: dict = Depends(get_current_user)) -> dict:
        if user["role"] not in roles:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You do not have permission for this action")
        return user

    return _dep


student_only = require_roles("student")
teacher_or_admin = require_roles("teacher", "admin")
admin_only = require_roles("admin")


def public_user(u: dict) -> dict:
    return {
        "id": str(u["_id"]), "email": u["email"], "full_name": u["full_name"], "role": u["role"],
        "is_active": u.get("is_active", True), "enrolled_subject_ids": [str(s) for s in u.get("enrolled_subject_ids", [])],
        "created_at": u.get("created_at").isoformat() if u.get("created_at") else None,
        "last_login_at": u.get("last_login_at").isoformat() if u.get("last_login_at") else None,
    }
