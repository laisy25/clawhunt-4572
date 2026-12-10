"""AC8：Alembic 基線迁移可在空库上一次跑通；数据字典/ER 图与模型一致。"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect

import conftest as cf
from app.models import Base

ROOT = Path(__file__).resolve().parents[1]


def test_migration_runs_on_empty_database(tmp_path):
    db = tmp_path / "migrated.db"
    url = f"sqlite+pysqlite:///{db.as_posix()}"
    env = {"DATABASE_URL": url, "PATH": ""}
    import os

    env["PATH"] = os.environ.get("PATH", "")
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=ROOT, capture_output=True, text=True, env={**os.environ, "DATABASE_URL": url},
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    engine = create_engine(url, future=True)
    tables = set(inspect(engine).get_table_names())
    engine.dispose()
    assert "alembic_version" in tables
    expected = set(Base.metadata.tables) - {"alembic_version"}
    assert expected.issubset(tables), expected - tables


def test_dictionary_matches_models():
    doc = (ROOT.parent / "docs" / "data-dictionary.md").read_text(encoding="utf-8")
    model_tables = set(Base.metadata.tables)
    documented = cf.dictionary_columns(doc)
    missing = model_tables - set(documented)
    assert not missing, f"数据字典缺少表：{sorted(missing)}"
    er = (ROOT.parent / "docs" / "er-diagram.md").read_text(encoding="utf-8")
    assert cf.er_tables(er) == model_tables, sorted(cf.er_tables(er) ^ model_tables)


def test_schema_after_migration_matches_dictionary_and_er(tmp_path):
    """AC8：迁移后的**实际表结构**（表名 + 列名）与模型、数据字典、ER 图逐项一致。"""
    import os

    db = tmp_path / "schema.db"
    url = f"sqlite+pysqlite:///{db.as_posix()}"
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=ROOT, capture_output=True, text=True,
        env={**os.environ, "DATABASE_URL": url},
    )
    assert proc.returncode == 0, proc.stderr[-2000:]

    engine = create_engine(url, future=True)
    inspector = inspect(engine)
    actual_tables = set(inspector.get_table_names()) - {"alembic_version"}
    engine.dispose()

    doc = (ROOT.parent / "docs" / "data-dictionary.md").read_text(encoding="utf-8")
    er = (ROOT.parent / "docs" / "er-diagram.md").read_text(encoding="utf-8")
    documented = cf.dictionary_columns(doc)

    # 表名三方一致：模型 = 实际库 = 数据字典，且 ER 图逐表列出
    assert actual_tables == set(Base.metadata.tables)
    assert set(documented) == actual_tables
    assert cf.er_tables(er) == actual_tables

    # 列表逐列一致：实际库的列名 = 模型列名 = 数据字典里写明的字段
    engine = create_engine(url, future=True)
    inspector = inspect(engine)
    for name, table in Base.metadata.tables.items():
        db_columns = {c["name"] for c in inspector.get_columns(name)}
        assert db_columns == {c.name for c in table.columns}, name
        assert db_columns == set(documented[name]), f"数据字典字段与库不一致：{name}"
    # 约束也落到实际库：关键部分唯一索引存在
    index_names = {idx["name"] for name in actual_tables for idx in inspector.get_indexes(name)}
    engine.dispose()
    assert {"uq_participation_event_person", "uq_checkin_active_participation",
            "uq_score_active", "uq_session_event_code"} <= index_names


def test_unique_indexes_are_partial_in_metadata():
    """约束落在数据库层：关键唯一索引带 deleted_at IS NULL 条件。"""
    targets = {
        "uq_participation_event_person",
        "uq_checkin_active_participation",
        "uq_score_active",
        "uq_session_event_code",
    }
    found = set()
    for table in Base.metadata.tables.values():
        for index in table.indexes:
            if index.name in targets:
                found.add(index.name)
                where = index.dialect_options["postgresql"].get("where")
                assert where is not None, f"{index.name} 缺 postgresql_where"
    assert found == targets
