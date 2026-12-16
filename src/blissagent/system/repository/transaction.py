"""事务范围：一次业务用例共享同一 Session 的仓储集合与事务边界。"""

from __future__ import annotations

from sqlalchemy.orm import Session

from blissagent.system.repository.audit import AuditRepository
from blissagent.system.repository.user import UserRepository


class TransactionScope:
    def __init__(self, session: Session) -> None:
        self._session = session
        self.users = UserRepository(session)
        self.audits = AuditRepository(session)

    def commit(self) -> None:
        self._session.commit()

    def rollback(self) -> None:
        self._session.rollback()
