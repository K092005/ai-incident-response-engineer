"""Engine / session factory. DATABASE_URL selects MySQL or SQLite (see config)."""
from __future__ import annotations

from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from aiops import config
from aiops.db.models import Base


@lru_cache(maxsize=1)
def engine():
    kw = {"pool_pre_ping": True}
    if config.DATABASE_URL.startswith("sqlite"):
        kw["connect_args"] = {"check_same_thread": False}
    eng = create_engine(config.DATABASE_URL, **kw)
    Base.metadata.create_all(eng)
    return eng


@lru_cache(maxsize=1)
def _factory():
    return sessionmaker(bind=engine(), expire_on_commit=False)


@contextmanager
def session_scope() -> Session:
    s = _factory()()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def db_kind() -> str:
    return engine().dialect.name
