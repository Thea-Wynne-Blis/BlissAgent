"""口令哈希（bcrypt）与 JWT 令牌服务。"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

from blissagent.common.errors import bad_request, unauthorized


class PasswordHasher:
    """bcrypt 口令哈希策略，封装口令强度规则与哈希实现。"""

    MIN_PASSWORD_LENGTH = 8
    MAX_PASSWORD_BYTES = 72
    _DUMMY_PASSWORD = "blissagent-dummy-password"

    def __init__(self, rounds: int) -> None:
        self._rounds = rounds
        self._dummy_hash: str | None = None
        self._dummy_lock = threading.Lock()

    def validate_strength(self, password: str) -> None:
        if len(password) < self.MIN_PASSWORD_LENGTH:
            raise bad_request("口令长度至少为 8 位")
        if len(password.encode("utf-8")) > self.MAX_PASSWORD_BYTES:
            raise bad_request("口令过长（最多 72 字节）")

    def hash(self, password: str) -> str:
        encoded = password.encode("utf-8")
        if len(encoded) > self.MAX_PASSWORD_BYTES:
            raise ValueError("口令超过 bcrypt 的 72 字节上限")
        return bcrypt.hashpw(encoded, bcrypt.gensalt(rounds=self._rounds)).decode("ascii")

    def verify(self, password: str, password_hash: str) -> bool:
        try:
            return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("ascii"))
        except ValueError:
            return False

    def verify_dummy(self, password: str) -> None:
        """对不存在的账号执行一次等价校验，降低用户名枚举的时序信号。"""
        if self._dummy_hash is None:
            with self._dummy_lock:
                if self._dummy_hash is None:
                    self._dummy_hash = self.hash(self._DUMMY_PASSWORD)
        self.verify(password, self._dummy_hash)


@dataclass(frozen=True, slots=True)
class TokenPayload:
    user_id: str
    tenant_id: str
    role: str
    token_version: int


class TokenService:
    """JWT 的签发与校验（固定算法、校验过期与必要声明）。"""

    def __init__(self, *, secret: str, algorithm: str, expire_minutes: int) -> None:
        self._secret = secret
        self._algorithm = algorithm
        self._expire_minutes = expire_minutes

    def issue(
        self,
        *,
        user_id: str,
        tenant_id: str,
        role: str,
        token_version: int,
    ) -> tuple[str, int]:
        now = datetime.now(timezone.utc)
        expires = now + timedelta(minutes=self._expire_minutes)
        payload = {
            "sub": user_id,
            "tenant_id": tenant_id,
            "role": role,
            "ver": token_version,
            "iat": int(now.timestamp()),
            "exp": int(expires.timestamp()),
        }
        token = jwt.encode(payload, self._secret, algorithm=self._algorithm)
        return token, int((expires - now).total_seconds())

    def decode(self, token: str) -> TokenPayload:
        try:
            payload = jwt.decode(
                token,
                self._secret,
                algorithms=[self._algorithm],
                options={"require": ["exp", "iat", "sub"]},
            )
        except jwt.PyJWTError as exc:
            raise unauthorized("登录状态无效或已过期") from exc

        sub = payload.get("sub")
        tenant_id = payload.get("tenant_id")
        role = payload.get("role")
        version = payload.get("ver")
        if (
            not isinstance(sub, str)
            or not isinstance(tenant_id, str)
            or not isinstance(role, str)
            or not isinstance(version, int)
        ):
            raise unauthorized("登录状态无效或已过期")
        return TokenPayload(
            user_id=sub,
            tenant_id=tenant_id,
            role=role,
            token_version=version,
        )
