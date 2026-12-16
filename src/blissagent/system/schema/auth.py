"""认证接口的请求模型。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from blissagent.system.schema.validators import TENANT_PATTERN


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)
    tenant_id: str = Field(default="default", pattern=TENANT_PATTERN)


class PasswordChangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=72)
