"""数据库引擎与会话（PostgreSQL 16 + psycopg）。"""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    pass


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

    def create_all(self) -> None:
        Base.metadata.create_all(self.engine)

    def dispose(self) -> None:
        self.engine.dispose()
