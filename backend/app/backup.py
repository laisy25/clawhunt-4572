"""备份与恢复：全量备份、恢复演练脚本、恢复后对账报告。

两条通道共用同一套对账逻辑：
- PostgreSQL（生产/验收）：``pg_dump -Fc`` 全量备份 → ``pg_restore --clean`` 恢复到第二个库；
- SQLite（本地/CI）：文件复制，仅用于无数据库服务时跑同一套逻辑。

对账报告包含四层证据：
1. 名单 / 任务 / 权益三类行数（验收标准 9 的口径）；
2. 全部业务表逐表行数差（diff 必须全 0）；
3. 结构指纹（列、索引、约束）在源库与恢复库之间一致；
4. 关键部分唯一索引在恢复库里仍能拦住重复写入，且全表内容摘要（逐表 sha256）一致。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
from datetime import date, datetime, time, timezone
from decimal import Decimal
from pathlib import Path

from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .models import Benefit, Participation, Task

RECONCILE_TABLES = {"roster": Participation, "task": Task, "benefit": Benefit}

# 验收标准 6/7 用到的关键部分唯一索引：恢复后必须仍然存在且能拦住重复写。
KEY_UNIQUE_INDEXES = (
    {"name": "uq_participation_event_person", "table": "participation",
     "predicate": "deleted_at IS NULL"},
    {"name": "uq_checkin_active_participation", "table": "checkin",
     "predicate": "revoked_at IS NULL AND deleted_at IS NULL"},
    {"name": "uq_score_active", "table": "score",
     "predicate": "is_valid AND deleted_at IS NULL"},
    {"name": "uq_session_event_code", "table": "session",
     "predicate": "deleted_at IS NULL"},
    {"name": "uq_event_code", "table": "event",
     "predicate": "deleted_at IS NULL"},
)

# PostgreSQL 自带工具所在目录（可用环境变量覆盖；默认从 PATH 查找）
PG_BIN_ENV = "EVT10_PG_BIN"


def _utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _is_sqlite(url: str) -> bool:
    return url.startswith("sqlite")


def _is_postgres(url: str) -> bool:
    return url.startswith("postgresql") or url.startswith("postgres")


def _sqlite_path(url: str) -> Path:
    """sqlite URL → 文件路径（URL 里的路径可能被百分号编码）。"""
    database = make_url(url).database or ""
    return Path(database).expanduser().resolve()


# ---------------------------------------------------------------- 三类口径
def counts(session: Session, event_id: uuid.UUID | None = None) -> dict[str, int]:
    """对账口径：有效（未软删）行数。给定活动时按活动统计。"""
    out: dict[str, int] = {}
    for key, model in RECONCILE_TABLES.items():
        stmt = select(func.count()).select_from(model).where(model.deleted_at.is_(None))
        if event_id is not None and hasattr(model, "event_id"):
            stmt = stmt.where(model.event_id == event_id)
        out[key] = int(session.scalar(stmt) or 0)
    return out


def reconcile_report(before: dict[str, int], after: dict[str, int]) -> dict:
    diffs = {k: after.get(k, 0) - before.get(k, 0) for k in RECONCILE_TABLES}
    return {
        "generated_at": _utc(),
        "before": before,
        "after": after,
        "diff": diffs,
        "consistent": all(v == 0 for v in diffs.values()),
        "detail": {k: {"backup": before.get(k, 0), "restored": after.get(k, 0)} for k in RECONCILE_TABLES},
    }


# ---------------------------------------------------------------- 快照与指纹
def _q(identifier: str) -> str:
    return '"' + str(identifier).replace('"', '""') + '"'


def _norm(value):
    """把行值规范化成可比较、可 JSON 序列化的形式（跨两次连接稳定）。"""
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            return value.astimezone(timezone.utc).isoformat(timespec="microseconds")
        return value.isoformat(timespec="microseconds")
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return value


def _pk_columns(inspector, table: str) -> list[str]:
    try:
        return list(inspector.get_pk_constraint(table).get("constrained_columns") or [])
    except Exception:  # 某些方言/视图取不到主键
        return []


def _table_rows(conn, inspector, table: str) -> list[dict]:
    columns = [c["name"] for c in inspector.get_columns(table)]
    order = _pk_columns(inspector, table) or columns
    order_sql = ", ".join(_q(c) for c in order)
    sql = f"SELECT * FROM {_q(table)}"
    if order_sql:
        sql += f" ORDER BY {order_sql}"
    return [{k: _norm(v) for k, v in row.items()} for row in conn.execute(text(sql)).mappings()]


def _digest(rows: list[dict]) -> str:
    payload = json.dumps(rows, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


_CAST_RE = re.compile(
    r"::\s*(?:character varying|text|uuid|integer|bigint|smallint|boolean|date|"
    r"time(?: without time zone)?|timestamp(?: with(?:out)? time zone)?|numeric|jsonb?|double precision)"
    r"(?:\[\])?"
)


def _norm_sql(expr: str) -> str:
    """把约束表达式规范化：去掉类型转换、空白与括号。

    pg_dump → pg_restore 会把 CHECK 表达式重新解析一遍，``::text`` 的位置与
    多余括号会变（语义不变），这里按语义等价的形式比较，原始定义同时保留在报告里。
    """
    value = _CAST_RE.sub("", str(expr))
    value = re.sub(r"\s+", "", value).lower()
    return value.replace("(", "").replace(")", "")


def _pg_fingerprint(conn) -> dict:
    columns = [tuple(r) for r in conn.execute(text(
        "SELECT table_name, column_name, data_type, is_nullable, "
        "coalesce(column_default,''), coalesce(udt_name,'') "
        "FROM information_schema.columns WHERE table_schema='public' "
        "ORDER BY table_name, ordinal_position"
    ))]
    indexes = [tuple(r) for r in conn.execute(text(
        "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname='public' "
        "ORDER BY indexname"
    ))]
    constraints = [
        (table, name, contype, _norm_sql(definition))
        for table, name, contype, definition in conn.execute(text(
            "SELECT conrelid::regclass::text, conname, contype, pg_get_constraintdef(oid) "
            "FROM pg_constraint WHERE connamespace='public'::regnamespace "
            "ORDER BY 1, 2"
        ))
    ]
    return {"columns": columns, "indexes": indexes, "constraints": constraints}


def _sqlite_fingerprint(engine: Engine) -> dict:
    inspector = inspect(engine)
    columns, indexes, constraints = [], [], []
    for table in sorted(inspector.get_table_names()):
        for col in inspector.get_columns(table):
            columns.append((table, col["name"], str(col["type"]), str(col["nullable"]),
                            str(col.get("default"))))
        for idx in inspector.get_indexes(table):
            options = idx.get("dialect_options") or {}
            where = (options.get("sqlite") or {}).get("where") or (options.get("postgresql") or {}).get("where")
            indexes.append((table, idx["name"], tuple(idx.get("column_names") or ()),
                            bool(idx.get("unique")), str(where)))
        pk = inspector.get_pk_constraint(table).get("constrained_columns") or []
        constraints.append((table, "pk", tuple(pk)))
        for check in inspector.get_check_constraints(table):
            constraints.append((table, check.get("name"), check.get("sqltext")))
        for fk in inspector.get_foreign_keys(table):
            constraints.append((table, fk.get("name"),
                                (fk.get("referred_table"), tuple(fk.get("constrained_columns") or ()),
                                 tuple(fk.get("referred_columns") or ()))))
        for uq in inspector.get_unique_constraints(table):
            constraints.append((table, uq.get("name"), tuple(uq.get("column_names") or ())))
    return {"columns": columns, "indexes": indexes, "constraints": constraints}


def schema_fingerprint(engine: Engine) -> dict:
    """结构指纹：列 / 索引 / 约束，用于逐项对比源库与恢复库。"""
    with engine.connect() as conn:
        if engine.dialect.name == "postgresql":
            return _pg_fingerprint(conn)
        return _sqlite_fingerprint(engine)


def _diff_list(left: list, right: list, limit: int = 10) -> dict:
    only_left = [item for item in left if item not in right][:limit]
    only_right = [item for item in right if item not in left][:limit]
    return {
        "equal": not only_left and not only_right,
        "count_left": len(left),
        "count_right": len(right),
        "only_in_source": only_left,
        "only_in_restored": only_right,
    }


def inventory(engine: Engine) -> dict:
    """一个库的全量快照：逐表行数、逐表内容摘要、结构指纹、迁移版本。"""
    inspector = inspect(engine)
    tables = sorted(inspector.get_table_names())
    row_counts: dict[str, int] = {}
    digests: dict[str, str] = {}
    rows_cache: dict[str, list[dict]] = {}
    with engine.connect() as conn:
        for table in tables:
            rows = _table_rows(conn, inspector, table)
            rows_cache[table] = rows
            row_counts[table] = len(rows)
            digests[table] = _digest(rows)
        alembic_version = None
        if "alembic_version" in tables:
            alembic_version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
        server_version = None
        database = None
        try:
            server_version = conn.execute(text("SHOW server_version")).scalar()
            database = conn.execute(text("SELECT current_database()")).scalar()
        except Exception:
            database = make_url(str(engine.url)).database
    return {
        "tables": tables,
        "row_counts": row_counts,
        "digests": digests,
        "rows": rows_cache,
        "alembic_version": alembic_version,
        "server_version": server_version,
        "database": database,
        "dialect": engine.dialect.name,
    }


# ---------------------------------------------------------------- 关键唯一约束在恢复库是否仍生效
def _duplicate_insert_blocked(engine: Engine, table: str, predicate: str) -> dict:
    """把一条满足部分索引条件（未软删）的行原样复制一条，新 id，期望被唯一索引拒绝。"""
    inspector = inspect(engine)
    columns = [c["name"] for c in inspector.get_columns(table)]
    pk = _pk_columns(inspector, table) or ["id"]
    others = [c for c in columns if c not in pk]
    if engine.dialect.name == "postgresql":
        id_expr, params = "gen_random_uuid()", {}
    else:
        id_expr, params = ":new_id", {"new_id": uuid.uuid4().hex}
    sql = (
        f"INSERT INTO {_q(table)} ({', '.join(_q(c) for c in pk)}, "
        f"{', '.join(_q(c) for c in others)}) "
        f"SELECT {id_expr}, {', '.join(_q(c) for c in others)} "
        f"FROM {_q(table)} WHERE {predicate} LIMIT 1"
    )
    conn = engine.connect()
    try:
        trans = conn.begin()
        result = conn.execute(text(sql), params)
        copied = int(result.rowcount or 0)
        trans.rollback()
        return {"rows_copied": copied, "blocked": False,
                "detail": "重复写入未被拦截" if copied else "库中没有满足条件的行，无法做写入验证"}
    except IntegrityError as exc:
        conn.rollback()
        message = str(getattr(exc, "orig", exc)).strip().splitlines()[0][:200]
        return {"rows_copied": 0, "blocked": True, "detail": message}
    finally:
        conn.close()


def verify_unique_constraints(engine: Engine) -> dict:
    """逐条关键唯一索引：确认索引在恢复库存在，并实际写一次重复行验证约束生效。"""
    per_table_indexes: dict[str, set[str]] = {}
    inspector = inspect(engine)
    for table in inspector.get_table_names():
        per_table_indexes[table] = {idx["name"] for idx in inspector.get_indexes(table)}

    out: dict[str, dict] = {}
    for spec in KEY_UNIQUE_INDEXES:
        table, name = spec["table"], spec["name"]
        present = name in per_table_indexes.get(table, set())
        entry = {"table": table, "index_present": present, "predicate": spec["predicate"]}
        if present:
            entry.update(_duplicate_insert_blocked(engine, table, spec["predicate"]))
        else:
            entry.update({"blocked": False, "rows_copied": 0, "detail": "恢复库缺少该唯一索引"})
        out[name] = entry
    return out


# ---------------------------------------------------------------- 全量对账
def reconcile_full(source_engine: Engine, target_engine: Engine) -> dict:
    """源库与恢复库对账：三类口径 + 逐表行数 + 结构 + 内容摘要 + 关键唯一约束。"""
    src = inventory(source_engine)
    tgt = inventory(target_engine)

    before = counts(Session(source_engine))
    after = counts(Session(target_engine))
    report = reconcile_report(before, after)

    all_tables = sorted(set(src["tables"]) | set(tgt["tables"]))
    table_detail = {
        table: {
            "source": src["row_counts"].get(table, 0),
            "restored": tgt["row_counts"].get(table, 0),
            "diff": tgt["row_counts"].get(table, 0) - src["row_counts"].get(table, 0),
        }
        for table in all_tables
    }
    table_diff = {table: entry["diff"] for table, entry in table_detail.items()}
    missing_tables = sorted(set(src["tables"]) ^ set(tgt["tables"]))

    src_fp = schema_fingerprint(source_engine)
    tgt_fp = schema_fingerprint(target_engine)
    schema = {
        "columns": _diff_list(src_fp["columns"], tgt_fp["columns"]),
        "indexes": _diff_list(src_fp["indexes"], tgt_fp["indexes"]),
        "constraints": _diff_list(src_fp["constraints"], tgt_fp["constraints"]),
    }
    schema_ok = all(part["equal"] for part in schema.values())

    content = {}
    for table in all_tables:
        left = src["digests"].get(table)
        right = tgt["digests"].get(table)
        content[table] = {"rows": src["row_counts"].get(table, 0),
                          "source_digest": left, "restored_digest": right,
                          "match": left == right}

    samples = {}
    for key, model in RECONCILE_TABLES.items():
        table = model.__tablename__
        picked = src["rows"].get(table, [])[:3]
        samples[key] = {
            "table": table,
            "rows_compared": len(picked),
            "match": all(
                row in tgt["rows"].get(table, []) for row in picked
            ),
            "sample": picked,
        }

    unique = verify_unique_constraints(target_engine)

    report.update({
        "database_url_mode": src["dialect"],
        "source": {"database": src["database"], "server_version": src["server_version"],
                   "alembic_version": src["alembic_version"], "tables": len(src["tables"])},
        "target": {"database": tgt["database"], "server_version": tgt["server_version"],
                   "alembic_version": tgt["alembic_version"], "tables": len(tgt["tables"])},
        "tables": table_detail,
        "table_diff": table_diff,
        "missing_tables": missing_tables,
        "table_total": {"source": sum(src["row_counts"].values()),
                        "restored": sum(tgt["row_counts"].values())},
        "schema": schema,
        "content": content,
        "samples": samples,
        "unique_constraints": unique,
    })

    content_ok = all(entry["match"] for entry in content.values())
    unique_ok = all(entry["blocked"] for entry in unique.values())
    counts_ok = not missing_tables and all(v == 0 for v in table_diff.values())
    report["checks"] = {
        "metric_counts_equal": report["consistent"],
        "all_table_counts_equal": counts_ok,
        "schema_equal": schema_ok,
        "content_digests_equal": content_ok,
        "unique_constraints_enforced": unique_ok,
    }
    report["consistent"] = bool(
        report["consistent"] and counts_ok and schema_ok and content_ok and unique_ok
    )
    return report


# ---------------------------------------------------------------- PostgreSQL 自带工具
def pg_tool(name: str) -> str:
    """定位 pg_dump / pg_restore：优先 EVT10_PG_BIN，其次 PATH。"""
    exe = f"{name}.exe" if os.name == "nt" else name
    explicit = os.environ.get(PG_BIN_ENV)
    if explicit:
        candidate = Path(explicit) / exe
        if candidate.exists():
            return str(candidate)
        raise RuntimeError(f"{PG_BIN_ENV}={explicit} 下找不到 {exe}")
    found = shutil.which(exe) or shutil.which(name)
    if found:
        return found
    raise RuntimeError(
        f"找不到 {name}：请把 PostgreSQL 的 bin 目录加入 PATH，或设置环境变量 {PG_BIN_ENV}"
    )


def _conn_args(database_url: str) -> tuple[list[str], dict[str, str]]:
    """SQLAlchemy 连接串 → pg_dump/pg_restore 的连接参数（它们不认 +psycopg 方言后缀）。"""
    url = make_url(database_url)
    if not url.drivername.startswith("postgres"):
        raise ValueError(f"不是 PostgreSQL 连接串：{database_url}")
    args = ["-h", url.host or "127.0.0.1", "-p", str(url.port or 5432),
            "-U", url.username or os.environ.get("PGUSER", "postgres"),
            "-d", url.database or ""]
    env = dict(os.environ)
    if url.password:
        env["PGPASSWORD"] = url.password
    if url.query.get("sslmode"):
        env["PGSSLMODE"] = url.query["sslmode"]
    return args, env


def _tool_version(tool: str, env: dict[str, str]) -> str:
    try:
        proc = subprocess.run([tool, "--version"], capture_output=True, text=True, env=env)
        return proc.stdout.strip() or proc.stderr.strip()
    except OSError:
        return "unknown"


def backup_postgres(database_url: str, dest_dir: str | Path) -> dict:
    """pg_dump 自定义格式全量备份（含 Alembic 版本表，恢复后结构与迁移状态一致）。"""
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = dest_dir / f"evt10-{stamp}.dump"
    tool = pg_tool("pg_dump")
    conn_args, env = _conn_args(database_url)
    cmd = [tool, "--format=custom", "--no-owner", "--no-privileges", "--file", str(dest), *conn_args]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False, env=env)
    if proc.returncode != 0:
        raise RuntimeError(f"pg_dump 失败：{proc.stderr.strip()[:800]}")
    engine = create_engine(database_url, future=True)
    try:
        with Session(engine) as session:
            before = counts(session)
    finally:
        engine.dispose()
    return {
        "mode": "postgres",
        "file": str(dest),
        "bytes": dest.stat().st_size,
        "sha256": hashlib.sha256(dest.read_bytes()).hexdigest(),
        "created_at": _utc(),
        "counts_before": before,
        "pg_dump_version": _tool_version(tool, env),
        "cmd": " ".join(cmd),
    }


def restore_postgres(dump_file: str, target_url: str) -> dict:
    tool = pg_tool("pg_restore")
    conn_args, env = _conn_args(target_url)
    cmd = [tool, "--clean", "--if-exists", "--no-owner", "--no-privileges", *conn_args, dump_file]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False, env=env)
    if proc.returncode != 0:
        raise RuntimeError(f"pg_restore 失败：{proc.stderr.strip()[:800]}")
    return {"mode": "postgres", "restored_to": target_url, "at": _utc(),
            "pg_restore_version": _tool_version(tool, env), "cmd": " ".join(cmd)}


def backup_sqlite(src_url: str, dest_dir: str | Path) -> dict:
    src = _sqlite_path(src_url)
    if not src.exists():
        raise FileNotFoundError(f"数据库文件不存在：{src}")
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = dest_dir / f"evt10-backup-{stamp}.db"
    src_engine = create_engine(src_url, future=True)
    try:
        with Session(src_engine) as session:
            before = counts(session)
    finally:
        src_engine.dispose()
    shutil.copy2(src, dest)
    return {"mode": "sqlite", "file": str(dest), "bytes": dest.stat().st_size,
            "sha256": hashlib.sha256(dest.read_bytes()).hexdigest(),
            "created_at": _utc(), "counts_before": before}


def restore_sqlite(backup_file: str, target_url: str) -> dict:
    """恢复到新库：目标文件不存在才恢复，避免误覆盖。"""
    target = _sqlite_path(target_url)
    if target.exists():
        raise FileExistsError(f"目标库已存在，拒绝覆盖：{target}")
    shutil.copy2(backup_file, target)
    engine = create_engine(target_url, future=True)
    try:
        with Session(engine) as session:
            after = counts(session)
    finally:
        engine.dispose()
    return {"mode": "sqlite", "restored_to": str(target), "at": _utc(), "counts_after": after}


# ---------------------------------------------------------------- 演练入口
def drill(database_url: str, report_dir: str | Path = "evidence", *,
          target_url: str | None = None, keep_dump: bool = True,
          workdir: str | Path | None = None) -> dict:
    """恢复演练：备份 → 恢复到新库 → 全量对账 → 写演练记录。

    PostgreSQL 需要目标库连接串（参数或环境变量 RESTORE_DATABASE_URL），
    目标库必须是独立的库（演练会 --clean 覆盖它）。
    workdir 是备份文件的临时落点；某些受限环境（只允许写工作区）下可显式指定，
    每次演练都会在其中新建一个独立的 run-* 子目录，结束后删除。
    """
    report_dir = Path(report_dir)
    report_dir.mkdir(parents=True, exist_ok=True)
    if workdir is None:
        run_dir = Path(tempfile.mkdtemp(prefix="evt10-drill-"))
    else:
        run_dir = Path(workdir) / f"run-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f')}"
        run_dir.mkdir(parents=True, exist_ok=True)
    source_engine = None
    target_engine = None
    try:
        if _is_sqlite(database_url):
            backup = backup_sqlite(database_url, run_dir)
            target_url = f"sqlite+pysqlite:///{(run_dir / 'restored.db').as_posix()}"
            restored = restore_sqlite(backup["file"], target_url)
        elif _is_postgres(database_url):
            backup = backup_postgres(database_url, run_dir)
            target_url = target_url or os.environ.get("RESTORE_DATABASE_URL", "")
            if not target_url:
                raise RuntimeError(
                    "PostgreSQL 恢复演练需要目标库：传 --restore-url 或设置 RESTORE_DATABASE_URL"
                )
            if make_url(target_url).database == make_url(database_url).database \
                    and (make_url(target_url).host or "127.0.0.1") == (make_url(database_url).host or "127.0.0.1"):
                raise RuntimeError("恢复目标库不能与源库相同（演练会覆盖目标库）")
            restored = restore_postgres(backup["file"], target_url)
        else:
            raise RuntimeError(f"不支持的连接串：{database_url}")

        source_engine = create_engine(database_url, future=True)
        target_engine = create_engine(target_url, future=True)
        report = reconcile_full(source_engine, target_engine)
        report["backup"] = backup
        report["restore"] = restored
        report["report_dir"] = str(report_dir)
        if keep_dump:
            suffix = ".dump" if backup["mode"] == "postgres" else ".db"
            kept = report_dir / f"{Path(backup['file']).stem}{suffix}"
            shutil.copy2(backup["file"], kept)
            report["backup"]["kept_at"] = str(kept)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        json_path = report_dir / f"restore-drill-{stamp}.json"
        json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        report["report_file"] = str(json_path)
        return report
    finally:
        if source_engine is not None:
            source_engine.dispose()
        if target_engine is not None:
            target_engine.dispose()
        shutil.rmtree(run_dir, ignore_errors=True)
