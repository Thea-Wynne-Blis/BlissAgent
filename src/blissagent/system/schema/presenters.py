"""用户域的响应装配。"""

from __future__ import annotations

from blissagent.system.entity import User
from blissagent.system.schema.user import UserOut


def user_payload(user: User) -> dict:
    return UserOut.model_validate(user).model_dump(mode="json")
