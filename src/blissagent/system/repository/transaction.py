"""事务范围：一次业务用例共享同一 Session 的仓储集合与事务边界。"""

from __future__ import annotations

from sqlalchemy.orm import Session

from blissagent.common.db import BaseTransactionScope
from blissagent.system.repository.audit import AuditRepository
from blissagent.system.repository.user import UserRepository


class TransactionScope(BaseTransactionScope):
    def __init__(self, session: Session) -> None:
        super().__init__(session)
        self.users = UserRepository(session)
        self.audits = AuditRepository(session)
