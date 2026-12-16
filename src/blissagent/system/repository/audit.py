"""审计仓储：只追加审计记录，不提交事务。"""

from __future__ import annotations

from sqlalchemy.orm import Session

from blissagent.system.entity import AuditLog


class AuditRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, record: AuditLog) -> None:
        self._session.add(record)
