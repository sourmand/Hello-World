"""Engine and session helpers. The schema is managed by Alembic migrations."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, event, inspect
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import ROOT, database_url

ALEMBIC_INI = ROOT / "alembic.ini"
INITIAL_REVISION = "0001"


def make_engine(url: str | None = None) -> Engine:
    url = url or database_url()
    kwargs: dict = {}
    if url in ("sqlite://", "sqlite:///:memory:"):
        kwargs = {"connect_args": {"check_same_thread": False}, "poolclass": StaticPool}
    engine = create_engine(url, **kwargs)
    if engine.dialect.name == "sqlite":

        @event.listens_for(engine, "connect")
        def _fk_on(dbapi_conn, _record):  # pragma: no cover - trivial
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

    return engine


def alembic_config(ini: Path = ALEMBIC_INI) -> Config:
    cfg = Config(str(ini))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    return cfg


def init_db(engine: Engine) -> None:
    """Bring the database to the latest migration.

    A database created by Milestone 1's create_all (tables but no alembic_version)
    is stamped at the initial revision first, so its data is kept.
    """
    with engine.begin() as conn:
        tables = set(inspect(conn).get_table_names())
        cfg = alembic_config()
        cfg.attributes["connection"] = conn
        if "household" in tables and "alembic_version" not in tables:
            command.stamp(cfg, INITIAL_REVISION)
        command.upgrade(cfg, "head")


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)
