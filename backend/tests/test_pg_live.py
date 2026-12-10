"""真 PostgreSQL 用例（AC8 / AC9）：空库迁移 + pg_dump/pg_restore 恢复对账。

只有在设置 ``EVT10_TEST_PG_URL`` 时运行；不给就跳过，套件的其余用例仍跑 SQLite。
连真库的跑法见 README「验证」一节，例如：

    set EVT10_TEST_PG_URL=postgresql+psycopg://postgres@127.0.0.1:45720/evt10_test
    set EVT10_TEST_PG_RESTORE_URL=postgresql+psycopg://postgres@127.0.0.1:45720/evt10_test_restore
    set EVT10_PG_BIN=<PostgreSQL bin 目录>
    python -m pytest
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

import conftest as cf
from app import backup, seed as seed_mod
from app.models import Base, Participation

ROOT = Path(__file__).resolve().parents[1]

pytestmark = pytest.mark.skipif(
    not cf.is_postgres_run(), reason="未设置 EVT10_TEST_PG_URL，跳过真 PostgreSQL 用例"
)


def _head_revision() -> str:
    versions = sorted((ROOT / "alembic" / "versions").glob("*.py"))
    assert len(versions) == 1, f"基线迁移应只有一个版本文件：{versions}"
    match = re.search(r"^revision\s*=\s*'([^']+)'", versions[0].read_text(encoding="utf-8"),
                      flags=re.MULTILINE)
    assert match, "迁移文件里没有 revision"
    return match.group(1)


def _admin_url() -> str:
    return make_url(cf.PG_URL).set(database="postgres").render_as_string(hide_password=False)


def _database_url(database: str) -> str:
    return make_url(cf.PG_URL).set(database=database).render_as_string(hide_password=False)


@pytest.fixture()
def admin_engine():
    engine = create_engine(_admin_url(), future=True, isolation_level="AUTOCOMMIT",
                           poolclass=NullPool)
    yield engine
    engine.dispose()


def test_pg_migration_on_empty_database_and_docs_match(admin_engine, tmp_path):
    """AC8：真 PostgreSQL 空库一次跑通迁移；实际表结构 = 模型 = 数据字典 = ER 图。"""
    name = f"evt10_mig_{uuid.uuid4().hex[:10]}"
    url = _database_url(name)
    with admin_engine.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    engine = create_engine(url, future=True, poolclass=NullPool)
    try:
        # 迁移前确认是空库
        with engine.connect() as conn:
            empty = conn.execute(text(
                "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'"
            )).scalar()
        assert empty == 0, "新建的库应当是空的"

        proc = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=ROOT, capture_output=True, text=True,
            env={**os.environ, "DATABASE_URL": url, "PYTHONUTF8": "1",
                 "PYTHONIOENCODING": "utf-8"},
        )
        assert proc.returncode == 0, (proc.stdout + proc.stderr)[-3000:]
        assert "Running upgrade" in proc.stderr, proc.stderr[-2000:]
        (tmp_path / "alembic-upgrade.log").write_text(proc.stdout + proc.stderr, encoding="utf-8")

        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        model_tables = set(Base.metadata.tables)
        assert len(model_tables) == 25
        assert tables == model_tables | {"alembic_version"}

        with engine.connect() as conn:
            version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
        assert version == _head_revision()

        # 列级一致：实际库 = 模型
        for table in sorted(model_tables):
            actual = {c["name"] for c in inspector.get_columns(table)}
            assert actual == {c.name for c in Base.metadata.tables[table].columns}, table

        # 关键部分唯一索引真实落在 PostgreSQL 里，且带 WHERE 谓词
        with engine.connect() as conn:
            index_defs = dict(conn.execute(text(
                "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname='public'"
            )).all())
        for spec in backup.KEY_UNIQUE_INDEXES:
            ddl = index_defs.get(spec["name"])
            assert ddl, f"PG 里缺少索引 {spec['name']}"
            assert "UNIQUE INDEX" in ddl
            normalized = backup._norm_sql(ddl)  # noqa: SLF001 - 复用同一套等价性规范化
            assert backup._norm_sql(spec["predicate"]) in normalized, (spec["name"], ddl)

        # 数据字典 / ER 图与实际库一致（表 + 字段）
        doc = (ROOT.parent / "docs" / "data-dictionary.md").read_text(encoding="utf-8")
        er = (ROOT.parent / "docs" / "er-diagram.md").read_text(encoding="utf-8")
        documented = cf.dictionary_columns(doc)
        assert set(documented) == tables - {"alembic_version"}
        for table, columns in documented.items():
            actual = {c["name"] for c in inspector.get_columns(table)}
            assert set(columns) == actual, (table, set(columns) ^ actual)
        assert cf.er_tables(er) == tables - {"alembic_version"}
    finally:
        engine.dispose()
        with admin_engine.connect() as conn:
            conn.execute(text(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = :name AND pid <> pg_backend_pid()"
            ), {"name": name})
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))


def test_pg_backup_restore_drill_reconciles(engine, session, tmp_path):
    """AC9：pg_dump -Fc → pg_restore --clean 到第二个库，逐表行数/结构/内容/唯一约束全一致。"""
    restore_url = os.environ.get("EVT10_TEST_PG_RESTORE_URL", "").strip()
    if not restore_url:
        pytest.skip("未设置 EVT10_TEST_PG_RESTORE_URL，跳过 pg_dump/pg_restore 演练")

    seed_mod.seed(session)
    session.commit()

    source_url = engine.url.render_as_string(hide_password=False)
    report = backup.drill(source_url, report_dir=tmp_path, target_url=restore_url, workdir=tmp_path)

    assert report["backup"]["mode"] == "postgres"
    assert report["backup"]["pg_dump_version"].startswith("pg_dump (PostgreSQL) 16"), \
        report["backup"]["pg_dump_version"]
    assert report["restore"]["pg_restore_version"].startswith("pg_restore (PostgreSQL) 16")
    assert report["consistent"] is True
    assert report["checks"] == {
        "metric_counts_equal": True,
        "all_table_counts_equal": True,
        "schema_equal": True,
        "content_digests_equal": True,
        "unique_constraints_enforced": True,
    }
    # 三类口径：名单 / 任务 / 权益
    assert report["diff"] == {"roster": 0, "task": 0, "benefit": 0}
    assert report["before"] == report["after"]
    assert report["before"]["roster"] == 500
    # 全部业务表逐表行数差为 0，且一行不少
    assert all(diff == 0 for diff in report["table_diff"].values())
    assert report["table_total"]["source"] == report["table_total"]["restored"]
    assert report["table_total"]["source"] > 1000
    # 内容摘要与抽样一致
    assert all(entry["match"] for entry in report["content"].values())
    assert all(sample["match"] for sample in report["samples"].values())
    # 关键唯一约束在恢复库仍能拦住重复写入
    assert all(entry["blocked"] for entry in report["unique_constraints"].values())
    assert set(report["unique_constraints"]) == {spec["name"] for spec in backup.KEY_UNIQUE_INDEXES}

    saved = json.loads(Path(report["report_file"]).read_text(encoding="utf-8"))
    assert saved["consistent"] is True
    assert saved["source"]["server_version"].startswith("16.9")
    assert Path(report["backup"]["kept_at"]).exists()

    # 直接查恢复库：500 条参与记录、4 场活动、迁移版本也一起恢复
    target = create_engine(restore_url, future=True, poolclass=NullPool)
    try:
        with Session(target) as verify:
            assert verify.scalar(select(func.count()).select_from(Participation)) == 500
        with target.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM event")).scalar() == 4
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() \
                == _head_revision()
    finally:
        target.dispose()
