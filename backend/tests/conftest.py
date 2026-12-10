"""测试夹具。

默认用 SQLite 临时库；设置 ``EVT10_TEST_PG_URL``（例如
``postgresql+psycopg://postgres@127.0.0.1:45720/evt10_test``）后整套用例改跑真 PostgreSQL：
同一组断言直接打在 PostgreSQL 16 上，不再依赖方言模拟。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.models import Base  # noqa: E402

PG_URL = os.environ.get("EVT10_TEST_PG_URL", "").strip()


def is_postgres_run() -> bool:
    return bool(PG_URL)


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _reset_postgres(engine) -> None:
    """建表（幂等）并清空数据，保证用例之间互不影响。"""
    tables = ", ".join(_quote(t.name) for t in Base.metadata.sorted_tables)
    with engine.begin() as conn:
        Base.metadata.create_all(bind=conn)
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))


@pytest.fixture(scope="session", autouse=True)
def _prepare_postgres_schema():
    """PG 模式下先用 Alembic 把测试库迁到 head，让整套用例跑在真实迁移产出的结构上。"""
    if not is_postgres_run():
        return
    import subprocess

    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT,
        capture_output=True, text=True,
        env={**os.environ, "DATABASE_URL": PG_URL, "PYTHONUTF8": "1",
             "PYTHONIOENCODING": "utf-8"},
    )
    if proc.returncode != 0:
        raise RuntimeError(
            "PG 测试库迁移失败（请确保 EVT10_TEST_PG_URL 指向一个空库）："
            + (proc.stdout + proc.stderr)[-2000:]
        )


@pytest.fixture()
def engine(tmp_path):
    if is_postgres_run():
        eng = create_engine(PG_URL, future=True, poolclass=NullPool)
        _reset_postgres(eng)
        yield eng
        eng.dispose()
        return
    url = f"sqlite+pysqlite:///{(tmp_path / 'test.db').as_posix()}"
    eng = create_engine(url, future=True, connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture()
def session(engine):
    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    with factory() as s:
        yield s


@pytest.fixture()
def event(session):
    from app.models import Event

    ev = Event(code="EVT-T-001", name="测试活动", start_date=None, end_date=None,
               date_tbd=True, timezone="Asia/Shanghai", created_by="pytest")
    session.add(ev)
    session.commit()
    return ev


def roster_csv(rows: list[dict], header: list[str] | None = None) -> bytes:
    import csv
    import io

    header = header or ["来源记录号", "姓名", "手机", "邮箱", "所在机构", "身份", "报名状态", "来源渠道"]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=header)
    writer.writeheader()
    for row in rows:
        writer.writerow({h: row.get(h, "") for h in header})
    return buf.getvalue().encode("utf-8-sig")


def roster_xlsx(rows: list[dict]) -> bytes:
    import io

    from openpyxl import Workbook

    header = ["来源记录号", "姓名", "手机", "邮箱", "所在机构", "身份", "报名状态", "来源渠道"]
    wb = Workbook()
    ws = wb.active
    ws.append(header)
    for row in rows:
        ws.append([row.get(h, "") for h in header])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def dictionary_columns(doc: str) -> dict[str, list[str]]:
    """从数据字典的 ``### <表>`` 小节解析出文档里写明的字段名。"""
    import re

    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in doc.splitlines():
        if line.startswith("### "):
            current = line[4:].strip()
            sections[current] = []
            continue
        if current and line.startswith("| `"):
            match = re.match(r"\| `([^`]+)`", line)
            if match:
                sections[current].append(match.group(1))
    return sections


def er_tables(doc: str) -> set[str]:
    """ER 图里列出的表（``## 表`` 小节的 ``- `table`：说明`` 行）。"""
    import re

    return set(re.findall(r"^- `([a-z_]+)`：", doc, flags=re.MULTILINE))
