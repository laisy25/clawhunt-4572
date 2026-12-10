"""恢复演练 CLI：备份 → 恢复到新库 → 全量对账 → 演练记录。

SQLite（本地/CI，仅验证同一套对账逻辑）：
    python -m scripts.restore_drill --url sqlite+pysqlite:///./evt10.db

PostgreSQL（生产与验收，pg_dump/pg_restore 真跑）：
    set DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:45720/evt10
    set RESTORE_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:45720/evt10_restore
    set EVT10_PG_BIN=C:\\...\\_pg\\ext\\pgsql\\bin          # 可选：pg_dump/pg_restore 不在 PATH 时
    python -m scripts.restore_drill --report-dir ..\\evidence
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import backup  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="EVT-10 备份恢复演练与对账")
    parser.add_argument("--url", default=os.environ.get("DATABASE_URL"), help="源库连接串")
    parser.add_argument("--restore-url", default=os.environ.get("RESTORE_DATABASE_URL"),
                        help="恢复目标库连接串（PostgreSQL 必填，且必须与源库不同）")
    parser.add_argument("--report-dir", default="evidence", help="演练记录输出目录")
    parser.add_argument("--no-keep-dump", action="store_true", help="不把备份文件复制到记录目录")
    parser.add_argument("--workdir", default=os.environ.get("EVT10_DRILL_WORKDIR"),
                        help="备份文件临时落点（默认系统临时目录；受限环境可指定工作区内目录）")
    args = parser.parse_args()
    if not args.url:
        parser.error("需要 --url 或环境变量 DATABASE_URL")

    report = backup.drill(args.url, report_dir=args.report_dir,
                          target_url=args.restore_url, keep_dump=not args.no_keep_dump,
                          workdir=args.workdir)
    summary = {
        "method": ("pg_dump -Fc → pg_restore --clean"
                   if report["backup"]["mode"] == "postgres" else "sqlite 文件复制"),
        "source": report["source"],
        "target": report["target"],
        "backup_file": report["backup"]["file"],
        "backup_bytes": report["backup"].get("bytes"),
        "tables": len(report["tables"]),
        "rows_before": report["table_total"]["source"],
        "rows_after": report["table_total"]["restored"],
        "before": report["before"],
        "after": report["after"],
        "diff": report["diff"],
        "table_diff": report["table_diff"],
        "checks": report["checks"],
        "consistent": report["consistent"],
        "report_file": report["report_file"],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if not report["consistent"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
