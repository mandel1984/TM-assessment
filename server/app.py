import base64
import hashlib
import hmac
import json
import os
import re
import time
from pathlib import Path
from typing import Any, Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

from server.db import Database, verify_password

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")

SESSION_SECRET = os.getenv("SESSION_SECRET", "dev-local-secret-change-in-production")
COOKIE_NAME = "tm_assess_session"
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").lower() in ("1", "true", "yes")
SESSION_TTL_SECONDS = 30 * 24 * 3600  # 30 days
DB_PATH = os.getenv("DB_PATH", "data/tm_assessment.db")

db = Database(DB_PATH)
db.ensure_default_admin(
    username=os.getenv("ADMIN_USERNAME", "admin"),
    password=os.getenv("ADMIN_PASSWORD", "Admin2026!"),
    display_name=os.getenv("ADMIN_DISPLAY_NAME", "总部管理员"),
)

app = FastAPI(title="儿童视听评估系统", docs_url=None, redoc_url=None)


# ---- Signed Session Cookie Helpers ----
def _sign(payload_b64: str) -> str:
    return hmac.new(SESSION_SECRET.encode("utf-8"), payload_b64.encode("utf-8"), hashlib.sha256).hexdigest()


def make_session_token(uid: int) -> str:
    payload = json.dumps({"uid": uid, "exp": int(time.time()) + SESSION_TTL_SECONDS}, separators=(",", ":"))
    b64 = base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii")
    return f"{b64}.{_sign(b64)}"


def parse_session_token(token: str) -> Optional[int]:
    try:
        b64, sig = token.split(".", 1)
        if not hmac.compare_digest(_sign(b64), sig):
            return None
        data = json.loads(base64.urlsafe_b64decode(b64.encode("ascii")).decode("utf-8"))
        if int(data.get("exp", 0)) < int(time.time()):
            return None
        return int(data["uid"])
    except Exception:
        return None


def get_current_user(request: Request) -> dict[str, Any]:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="请先登录")
    uid = parse_session_token(token)
    if uid is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="登录已过期，请重新登录")
    user = db.get_user_by_id(uid)
    if not user or not user["is_active"]:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="账号不存在或已禁用")
    return user


def require_user_manager(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if user["role"] not in ("admin", "manager"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="仅管理员或机构主管可执行此操作")
    return user


def _public_user(user: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": user["id"],
        "username": user["username"],
        "display_name": user["display_name"],
        "role": user["role"],
        "parent_id": user.get("parent_id"),
    }


# ---- Request Schemas ----
class LoginReq(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)


class VerifyPwdReq(BaseModel):
    password: str = Field(..., min_length=1, max_length=128)


class ChangePwdReq(BaseModel):
    old_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=4, max_length=128)


class CreateUserReq(BaseModel):
    username: str = Field(..., min_length=2, max_length=32)
    display_name: str = Field(..., min_length=1, max_length=40)
    password: str = Field(..., min_length=4, max_length=128)
    role: str = "staff"
    parent_id: Optional[int] = None


class UpdateUserReq(BaseModel):
    display_name: Optional[str] = Field(None, min_length=1, max_length=40)
    password: Optional[str] = Field(None, min_length=4, max_length=128)
    is_active: Optional[bool] = None
    role: Optional[str] = None
    parent_id: Optional[int] = None


# ---- Health & Frontend ----
@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"ok": True, "mode": "cloud"}


@app.get("/", response_class=HTMLResponse)
def serve_index():
    idx = ROOT_DIR / "index.html"
    if not idx.exists():
        raise HTTPException(status_code=500, detail="index.html missing")
    return FileResponse(idx, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})


# ---- Auth Routes ----
@app.get("/api/auth/me")
def auth_me(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return {"user": _public_user(user)}


@app.post("/api/auth/login")
def auth_login(req: LoginReq, response: Response) -> dict[str, Any]:
    user = db.get_user_by_username(req.username)
    if not user or not verify_password(req.password, user["password_hash"]):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="账号或密码错误")
    if not user["is_active"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="该账号已被禁用，请联系管理员")
    token = make_session_token(user["id"])
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=COOKIE_SECURE,
        path="/",
    )
    return {"ok": True, "user": _public_user(user)}


@app.post("/api/auth/logout")
def auth_logout(response: Response) -> dict[str, Any]:
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True}


@app.post("/api/auth/verify")
def auth_verify(req: VerifyPwdReq, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if not verify_password(req.password, user["password_hash"]):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="密码不正确")
    return {"ok": True}


@app.post("/api/auth/change-password")
def auth_change_password(req: ChangePwdReq, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if not verify_password(req.old_password, user["password_hash"]):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="原密码不正确")
    db.update_user(user["id"], password=req.new_password)
    return {"ok": True}


# ---- Admin & Manager User Management ----
@app.get("/api/admin/users")
def admin_list_users(actor: dict[str, Any] = Depends(require_user_manager)) -> dict[str, Any]:
    return {"users": db.list_users_with_counts(actor)}


@app.post("/api/admin/users")
def admin_create_user(req: CreateUserReq, actor: dict[str, Any] = Depends(require_user_manager)) -> dict[str, Any]:
    uname = req.username.strip()
    if not re.match(r"^[A-Za-z0-9_.-]{2,32}$", uname):
        raise HTTPException(status_code=400, detail="登录名仅支持 2-32 位字母、数字、下划线或短横线")
    if db.get_user_by_username(uname):
        raise HTTPException(status_code=409, detail="该登录名已存在")

    if actor["role"] == "manager":
        # Manager can only create subordinate staff accounts under themselves
        role = "staff"
        parent_id = actor["id"]
    else:
        role = req.role if req.role in ("admin", "manager", "staff") else "staff"
        parent_id = req.parent_id if role == "staff" else None
        if parent_id is not None:
            parent_u = db.get_user_by_id(parent_id)
            if not parent_u or parent_u["role"] not in ("manager", "admin"):
                raise HTTPException(status_code=400, detail="指定的上级账号无效")

    created = db.create_user(uname, req.display_name, req.password, role, parent_id)
    return {"ok": True, "user": created}


@app.patch("/api/admin/users/{uid}")
def admin_update_user(uid: int, req: UpdateUserReq, actor: dict[str, Any] = Depends(require_user_manager)) -> dict[str, Any]:
    target = db.get_user_by_id(uid)
    if not target:
        raise HTTPException(status_code=404, detail="账号不存在")

    if actor["role"] == "manager":
        if target.get("parent_id") != actor["id"]:
            raise HTTPException(status_code=403, detail="无权操作非本机构下级账号")
        updated = db.update_user(
            uid,
            display_name=req.display_name,
            password=req.password,
            is_active=req.is_active,
        )
        return {"ok": True, "user": updated}

    # Admin path
    if target["id"] == actor["id"]:
        if req.is_active is False:
            raise HTTPException(status_code=400, detail="不能禁用当前登录的管理员账号")
        if req.role and req.role != "admin":
            raise HTTPException(status_code=400, detail="不能降级当前登录的管理员账号")
    if target["role"] == "admin" and (req.is_active is False or (req.role and req.role != "admin")):
        if db.count_active_admins() <= 1:
            raise HTTPException(status_code=400, detail="系统至少需要保留一个启用的管理员账号")

    parent_arg: Any = ...
    if req.parent_id is not None:
        if req.parent_id == 0:
            parent_arg = None
        else:
            parent_u = db.get_user_by_id(req.parent_id)
            if not parent_u or parent_u["role"] not in ("manager", "admin") or parent_u["id"] == uid:
                raise HTTPException(status_code=400, detail="指定的上级账号无效")
            parent_arg = req.parent_id

    updated = db.update_user(
        uid,
        display_name=req.display_name,
        password=req.password,
        is_active=req.is_active,
        role=req.role,
        parent_id=parent_arg,
    )
    return {"ok": True, "user": updated}


@app.delete("/api/admin/users/{uid}")
def admin_delete_user(uid: int, actor: dict[str, Any] = Depends(require_user_manager)) -> dict[str, Any]:
    if uid == actor["id"]:
        raise HTTPException(status_code=400, detail="不能删除当前登录的账号")
    target = db.get_user_by_id(uid)
    if not target:
        raise HTTPException(status_code=404, detail="账号不存在")
    if actor["role"] == "manager":
        if target.get("parent_id") != actor["id"]:
            raise HTTPException(status_code=403, detail="无权删除非本机构下级账号")
    elif target["role"] == "admin" and db.count_active_admins() <= 1:
        raise HTTPException(status_code=400, detail="不能删除最后一个管理员账号")
    ok, msg = db.delete_user(uid)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"ok": True}


# ---- Public Customer QR Submission Routes (No Login Required) ----
def _resolve_active_owner(username: str) -> dict[str, Any]:
    owner = db.get_user_by_username(username)
    if not owner or not owner["is_active"]:
        raise HTTPException(status_code=404, detail="该测评链接对应的账号无效或已停用")
    return owner


@app.get("/api/public/owner/{username}")
def public_get_owner(username: str) -> dict[str, Any]:
    owner = _resolve_active_owner(username)
    return {"ok": True, "username": owner["username"], "display_name": owner["display_name"]}


@app.post("/api/public/lite/{username}")
def public_submit_lite(username: str, payload: dict[str, Any]) -> dict[str, Any]:
    owner = _resolve_active_owner(username)
    if not isinstance(payload, dict) or not payload.get("answers"):
        raise HTTPException(status_code=400, detail="问卷数据不完整")
    saved = db.upsert_lite_record(owner["id"], payload, allowed_owners=[owner["id"]])
    return {"ok": True, "id": saved["id"], "owner_name": owner["display_name"]}


@app.post("/api/public/full/{username}")
def public_submit_full(username: str, payload: dict[str, Any]) -> dict[str, Any]:
    owner = _resolve_active_owner(username)
    if not isinstance(payload, dict) or not payload.get("name"):
        raise HTTPException(status_code=400, detail="档案数据不完整")
    saved = db.upsert_full_archive(owner["id"], payload, allowed_owners=[owner["id"]])
    return {"ok": True, "id": saved["id"], "owner_name": owner["display_name"]}


# ---- Authenticated Lite Records Routes ----
@app.get("/api/lite/records")
def list_lite(owner_id: Optional[int] = None, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return {"records": db.list_lite_records(user, owner_id)}


@app.post("/api/lite/records")
def save_lite(payload: dict[str, Any], user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    allowed = db.get_visible_owner_ids(user)
    saved = db.upsert_lite_record(user["id"], payload, allowed_owners=allowed)
    return {"ok": True, "record": saved}


@app.delete("/api/lite/records/{rid}")
def delete_lite(rid: int, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    ok = db.delete_lite_record(user, rid)
    if not ok:
        raise HTTPException(status_code=404, detail="记录不存在或无权删除")
    return {"ok": True}


# ---- Authenticated Full Archives Routes ----
@app.get("/api/full/archives")
def list_full(owner_id: Optional[int] = None, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return {"archives": db.list_full_archives(user, owner_id)}


@app.post("/api/full/archives")
def save_full(payload: dict[str, Any], user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    allowed = db.get_visible_owner_ids(user)
    saved = db.upsert_full_archive(user["id"], payload, allowed_owners=allowed)
    return {"ok": True, "archive": saved}


@app.delete("/api/full/archives/{aid}")
def delete_full(aid: str, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    ok = db.delete_full_archive(user, aid)
    if not ok:
        raise HTTPException(status_code=404, detail="档案不存在或无权删除")
    return {"ok": True}
