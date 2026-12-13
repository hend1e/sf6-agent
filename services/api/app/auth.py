"""Account authentication, revocable sessions and administrator operations."""

import asyncio
import hashlib
import hmac
import secrets
import unicodedata
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, SecretStr, field_validator

router = APIRouter(prefix="/api/v1/auth", tags=["账号"])
COOKIE = "roundlab_session"
LIFETIME = 7 * 24 * 3600
PUBLIC = {"/api/v1/auth/" + name for name in ("login", "register", "logout", "me")}
HASH_SLOTS = asyncio.Semaphore(2)


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str
    password: SecretStr

    @field_validator("username")
    @classmethod
    def normalize(cls, value):
        name = unicodedata.normalize("NFKC", value.strip())
        if not 2 <= len(name) <= 32 or not all(c.isalnum() or c in "_-" for c in name):
            raise ValueError("用户名应为 2 至 32 位汉字、字母、数字、下划线或短横线")
        return name

    @field_validator("password")
    @classmethod
    def check_password(cls, value):
        raw = value.get_secret_value()
        if not 8 <= len(raw) <= 128 or not raw.strip():
            raise ValueError("密码应为 8 至 128 位，且不能全为空白")
        return value


class Registration(Credentials):
    setup_code: SecretStr | None = None


class Activation(BaseModel):
    setup_code: SecretStr


class AccountStatus(BaseModel):
    enabled: bool


def digest(value):
    return hashlib.sha256(value.encode()).digest()


def derive(password, salt):
    key = hashlib.scrypt(
        password.encode(), salt=salt, n=2**15, r=8, p=3, dklen=32, maxmem=64 * 1024 * 1024
    )
    return f"scrypt-v1:{salt.hex()}:{key.hex()}"


async def password_hash(password, stored=None):
    salt = bytes.fromhex(stored.split(":")[1]) if stored else secrets.token_bytes(16)
    async with HASH_SLOTS:
        return await asyncio.to_thread(derive, password.get_secret_value(), salt)


def public_account(row):
    return {key: row[key] for key in ("id", "username", "role")}


async def authenticate(request: Request, call_next):
    path = request.url.path.rstrip("/")
    if not path.startswith("/api/"):
        return await call_next(request)
    origin = request.headers.get("origin")
    if (
        request.method not in ("GET", "HEAD", "OPTIONS")
        and origin
        and origin != str(request.base_url).rstrip("/")
    ):
        return JSONResponse({"detail": "请从应用页面重新提交。"}, status_code=403)
    request.state.account = None
    token = request.cookies.get(COOKIE)
    if token:
        request.state.account = await request.app.state.pool.fetchrow(
            """SELECT a.id,a.username,a.role FROM login_sessions s
            JOIN accounts a ON a.id=s.account_id WHERE s.token_hash=$1
            AND s.expires_at>now() AND a.enabled""",
            digest(token),
        )
    if path not in PUBLIC and not request.state.account:
        return JSONResponse({"detail": "请先登录。"}, status_code=401)
    if request.state.account:
        request.state.user_id = request.state.account["id"]
    response = await call_next(request)
    response.headers["Cache-Control"] = "private, no-store"
    return response


async def issue_session(conn, request, response, account_id):
    token = secrets.token_urlsafe(32)
    await conn.execute("DELETE FROM login_sessions WHERE expires_at<=now()")
    if old := request.cookies.get(COOKIE):
        await conn.execute("DELETE FROM login_sessions WHERE token_hash=$1", digest(old))
    await conn.execute(
        """INSERT INTO login_sessions(token_hash,account_id,expires_at)
        VALUES ($1,$2,now()+$3 * interval '1 second')""",
        digest(token),
        account_id,
        LIFETIME,
    )
    response.set_cookie(
        COOKIE,
        token,
        max_age=LIFETIME,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
        path="/",
    )


async def claim_legacy(conn, account_id, setup_code):
    # Consuming the code and assigning existing data must commit together.
    accepted = await conn.fetchval(
        "DELETE FROM owner_setup WHERE code_hash=$1 RETURNING singleton",
        digest(setup_code.get_secret_value().strip()),
    )
    if not accepted:
        raise HTTPException(400, "导入码无效或已使用。")
    await conn.execute("UPDATE accounts SET role='admin' WHERE id=$1", account_id)
    for table in ("recordings", "training", "conversations", "agent_runs"):
        await conn.execute(f"UPDATE {table} SET owner_id=$1 WHERE owner_id IS NULL", account_id)


@router.get("/me")
async def me(request: Request):
    row = request.state.account
    setup = await request.app.state.pool.fetchval("SELECT EXISTS(SELECT 1 FROM owner_setup)")
    return {"user": public_account(row) if row else None, "setup": setup}


@router.post("/register", status_code=201)
async def register(request: Request, response: Response, body: Registration):
    hashed = await password_hash(body.password)
    async with request.app.state.pool.acquire() as conn, conn.transaction():
        row = await conn.fetchrow(
            """INSERT INTO accounts(id,username,username_key,password_hash)
            VALUES($1,$2,$3,$4) ON CONFLICT(username_key) DO NOTHING RETURNING id,username,role""",
            uuid4(),
            body.username,
            body.username.casefold(),
            hashed,
        )
        if not row:
            raise HTTPException(409, "用户名已被使用。")
        user = public_account(row)
        if body.setup_code:
            await claim_legacy(conn, row["id"], body.setup_code)
            user["role"] = "admin"
        await issue_session(conn, request, response, row["id"])
    return user


@router.post("/login")
async def login(request: Request, response: Response, body: Credentials):
    pool = request.app.state.pool
    row = await pool.fetchrow("SELECT * FROM accounts WHERE username_key=$1", body.username.casefold())
    candidate = await password_hash(body.password, row["password_hash"] if row else None)
    if not row or not hmac.compare_digest(candidate, row["password_hash"]):
        raise HTTPException(401, "用户名或密码错误。")
    async with pool.acquire() as conn, conn.transaction():
        current = await conn.fetchrow("SELECT * FROM accounts WHERE id=$1 FOR UPDATE", row["id"])
        if not current or not current["enabled"]:
            raise HTTPException(403, "账号已停用，请联系管理员。")
        await issue_session(conn, request, response, current["id"])
    return public_account(current)


@router.post("/logout")
async def logout(request: Request, response: Response):
    if token := request.cookies.get(COOKIE):
        await request.app.state.pool.execute(
            "DELETE FROM login_sessions WHERE token_hash=$1", digest(token)
        )
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.post("/activate")
async def activate(request: Request, body: Activation):
    async with request.app.state.pool.acquire() as conn, conn.transaction():
        await claim_legacy(conn, request.state.user_id, body.setup_code)
    return {**public_account(request.state.account), "role": "admin"}


def require_admin(request: Request):
    if request.state.account["role"] != "admin":
        raise HTTPException(403, "需要管理员权限。")


@router.get("/accounts", dependencies=[Depends(require_admin)])
async def accounts(request: Request):
    rows = await request.app.state.pool.fetch(
        "SELECT id,username,role,enabled,created_at FROM accounts ORDER BY created_at DESC"
    )
    return [dict(row) for row in rows]


@router.patch("/accounts/{account_id}", dependencies=[Depends(require_admin)])
async def set_enabled(request: Request, account_id: UUID, body: AccountStatus):
    async with request.app.state.pool.acquire() as conn, conn.transaction():
        updated = await conn.fetchrow(
            """UPDATE accounts SET enabled=$2 WHERE id=$1 AND role='player'
            RETURNING id,username,role,enabled,created_at""",
            account_id,
            body.enabled,
        )
        if not updated:
            raise HTTPException(404, "没有这个普通玩家账号。")
        if not body.enabled:
            await conn.execute("DELETE FROM login_sessions WHERE account_id=$1", account_id)
    return dict(updated)
