"""数据库引擎与会话（PostgreSQL 16 + psycopg）。"""

from __future__ import annotations

from contextlib import AbstractContextManager, contextmanager
from typing import Callable, Iterator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

SessionScope = Callable[[], AbstractContextManager[Session]]


class Base(DeclarativeBase):
    pass


class BaseTransactionScope:
    """共享同一 Session 的事务边界；子类在此基础上暴露各自的仓储集合。"""

    def __init__(self, session: Session) -> None:
        self._session = session

    def commit(self) -> None:
        self._session.commit()

    def flush(self) -> None:
        """把待写入的实体送到数据库，保证后续插入的外键可见。"""
        self._session.flush()

    def rollback(self) -> None:
        self._session.rollback()


def escape_like(value: str) -> str:
    """转义 LIKE 通配符；配合 ``escape="\\\\"`` 使用。"""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def build_engine(url: str) -> Engine:
    """只接受 PostgreSQL（psycopg3）连接串，避免误连到其他数据库。"""
    parsed = make_url(url)
    if (
        parsed.get_backend_name() != "postgresql"
        or parsed.drivername != "postgresql+psycopg"
    ):
        raise RuntimeError("仅支持 PostgreSQL 数据库（postgresql+psycopg://）")
    # connect_timeout 让不可达的数据库快速失败，而不是让请求线程无限等待
    return create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 10})


class Database:
    """连接池与会话工厂的封装。"""

    def __init__(self, url: str) -> None:
        self.url = url
        self.engine = build_engine(url)
        self._session_factory = sessionmaker(
            bind=self.engine,
            autoflush=False,
            expire_on_commit=False,
            class_=Session,
        )

    def session(self) -> Session:
        return self._session_factory()

    @contextmanager
    def session_scope(self) -> Iterator[Session]:
        """委托给调用方的会话上下文：异常回滚、结束关闭。

        是否提交由事务作用域决定（例如 ``RagTransactionScope.commit``）。
        """
        session = self._session_factory()
        try:
            yield session
        except BaseException:
            session.rollback()
            raise
        finally:
            session.close()

    def create_all(self) -> None:
        Base.metadata.create_all(self.engine)

    def dispose(self) -> None:
        self.engine.dispose()
