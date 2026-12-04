from __future__ import annotations

import logging

from fastapi import APIRouter, Depends
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

from app.api.deps import get_current_user, public_user
from app.core.errors import AppError, ConflictError
from app.core.rate_limit import rate_limit
from app.core.security import create_access_token, hash_password, verify_password
from app.database import collections as C
from app.database.mongo import get_db
from app.schemas.requests import LoginRequest, RegisterRequest
from app.utils.common import utcnow

router = APIRouter(prefix="/api/auth", tags=["Authentication"])
log = logging.getLogger("app.auth")


class InvalidCredentials(AppError):
    status_code = 401
    code = "invalid_credentials"


@router.post("/register", status_code=201, dependencies=[Depends(rate_limit("auth"))])
def register(body: RegisterRequest, db: Database = Depends(get_db)):
    email = body.email.lower()
    now = utcnow()
    doc = {"email": email, "password_hash": hash_password(body.password), "full_name": body.full_name.strip(),
           "role": body.role, "is_active": True, "enrolled_subject_ids": [], "created_at": now, "updated_at": now}
    try:
        uid = db[C.USERS].insert_one(doc).inserted_id
    except DuplicateKeyError:
        raise ConflictError("An account with this email already exists") from None
    doc["_id"] = uid
    if body.role == "teacher":
        db[C.TEACHERS].insert_one({"user_id": uid, "department": body.department or "", "created_at": now})
    log.info("Registered %s user %s", body.role, uid)
    return {"access_token": create_access_token(str(uid), body.role), "token_type": "bearer", "user": public_user(doc)}


@router.post("/login", dependencies=[Depends(rate_limit("auth"))])
def login(body: LoginRequest, db: Database = Depends(get_db)):
    user = db[C.USERS].find_one({"email": body.email.lower()})
    if not user or not verify_password(body.password, user["password_hash"]):
        raise InvalidCredentials("Incorrect email or password")
    if not user.get("is_active", True):
        raise InvalidCredentials("This account has been deactivated")
    db[C.USERS].update_one({"_id": user["_id"]}, {"$set": {"last_login_at": utcnow()}})
    return {"access_token": create_access_token(str(user["_id"]), user["role"]), "token_type": "bearer", "user": public_user(user)}


@router.get("/me")
def me(user: dict = Depends(get_current_user)):
    return public_user(user)
