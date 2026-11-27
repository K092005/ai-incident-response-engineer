"""Engine / session factory. DATABASE_URL selects MySQL or SQLite (see config)."""
from __future__ import annotations

from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import create_engine, inspect, text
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
    _add_missing_columns(eng)
    return eng


def _add_missing_columns(eng) -> None:
    """create_all() never alters existing tables. Columns added to a model later
    (e.g. incidents.project_id in P14) are added here as NULLable columns, so an
    existing database keeps all its rows. Only additive; nothing is dropped or changed."""
    insp = inspect(eng)
    existing_tables = set(insp.get_table_names())
    with eng.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if table.name not in existing_tables:
                continue
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in have or not col.nullable:
                    continue
                ddl_type = col.type.compile(dialect=eng.dialect)
                conn.execute(text(f'ALTER TABLE {table.name} ADD COLUMN {col.name} {ddl_type}'))
                if col.index:
                    conn.execute(text(f'CREATE INDEX ix_{table.name}_{col.name} ON {table.name} ({col.name})'))
            # indexes declared later on columns that already existed (e.g. incidents.start_time in P15)
            # (only when every indexed column exists: a NOT NULL column missing from an old table is never added)
            have_ix = {i["name"] for i in insp.get_indexes(table.name)}
            cols_now = have | {c.name for c in table.columns if c.nullable}
            for ix in table.indexes:
                if ix.name not in have_ix and all(c.name in cols_now for c in ix.columns):
                    ix.create(bind=conn, checkfirst=True)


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
