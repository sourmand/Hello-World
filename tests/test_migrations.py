"""Every schema change goes through a migration: these tests fail if models and
migrations drift apart, or if a migration cannot be undone."""

from __future__ import annotations

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError

from app.db import alembic_config, init_db, make_engine
from app.models import Base

APP_TABLES = {t.name for t in Base.metadata.sorted_tables}


def _run(engine, *steps):
    with engine.begin() as conn:
        cfg = alembic_config()
        cfg.attributes["connection"] = conn
        for fn, rev in steps:
            fn(cfg, rev)


def _tables(engine) -> set[str]:
    return set(inspect(engine).get_table_names()) - {"alembic_version"}


def test_upgrade_then_downgrade_on_empty_db(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'm.db'}")
    _run(engine, (command.upgrade, "head"))
    assert _tables(engine) == APP_TABLES
    _run(engine, (command.downgrade, "base"))
    assert _tables(engine) == set()
    _run(engine, (command.upgrade, "head"))  # and back up again
    assert _tables(engine) == APP_TABLES


def test_each_revision_steps_down_and_up(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'm.db'}")
    revisions = [s.revision for s in ScriptDirectory.from_config(alembic_config()).walk_revisions()]
    _run(engine, (command.upgrade, "head"))
    for _ in revisions:
        _run(engine, (command.downgrade, "-1"), (command.upgrade, "+1"), (command.downgrade, "-1"))
    assert _tables(engine) == set()


def test_models_match_migrations(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'm.db'}")
    init_db(engine)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == [], f"models changed without a migration: {diff}"


def test_milestone1_database_is_stamped_and_kept(tmp_path):
    """A DB made by Milestone 1's create_all keeps its data when migrations take over."""
    from sqlalchemy import text

    engine = make_engine(f"sqlite:///{tmp_path / 'm1.db'}")
    _run(engine, (command.upgrade, "0001"))
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE alembic_version"))
        conn.execute(text("INSERT INTO household (name, created_at) VALUES ('Kept', '2026-01-01')"))
        conn.execute(
            text(
                "INSERT INTO member (household_id, name, created_at) VALUES (1, 'M', '2026-01-01')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO account (household_id, holder_member_id, name, institution,"
                " asset_type,"
                " source, liquidity, is_active, created_at, updated_at) VALUES"
                " (1, 1, 'A', 'I', 'savings', 'manual', 'liquid', 1, '2026-01-01', '2026-01-01')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO holding (account_id, instrument_name, value_paise, as_of, source,"
                " source_ref, updated_at) VALUES (1, 'H', 12345, '2026-01-01', 'manual', 'r',"
                " '2026-01-01')"
            )
        )
    init_db(engine)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT name FROM household")).scalar_one() == "Kept"
        assert conn.execute(text("SELECT value_paise FROM holding")).scalar_one() == 12345
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0002"
    # The 'exactly one amount' CHECK survives the table rebuild in migration 0002.
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(text("UPDATE holding SET outstanding_paise = 1"))
