"""打印当前数据库实例与库的清单：版本、locale、迁移版本、逐表行数。

用于留证据（AC8 迁移 / AC10 演练数据 / AC9 备份前口径），任何一次都可重跑：

    python -m scripts.pg_inventory --url postgresql+psycopg://postgres@127.0.0.1:45720/evt10
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, inspect, text  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="EVT-10 数据库清单")
    parser.add_argument("--url", default=os.environ.get("DATABASE_URL"), help="连接串")
    args = parser.parse_args()
    if not args.url:
        parser.error("需要 --url 或环境变量 DATABASE_URL")

    engine = create_engine(args.url, future=True)
    try:
        with engine.connect() as conn:
            print(f"采集时间(UTC): {datetime.now(timezone.utc).isoformat(timespec='seconds')}")
            print(f"连接串: {engine.url.render_as_string(hide_password=True)}")
            if engine.dialect.name == "postgresql":
                print(f"服务端: {conn.execute(text('SELECT version()')).scalar()}")
                row = conn.execute(text(
                    "SELECT current_database(), pg_encoding_to_char(encoding), datcollate, "
                    "datctype, datlocprovider, coalesce(daticulocale,'') "
                    "FROM pg_database WHERE datname = current_database()"
                )).one()
                provider = {"i": "icu", "c": "libc", "b": "builtin"}.get(row[4], row[4])
                print(f"库: {row[0]}  编码: {row[1]}  LC_COLLATE: {row[2]}  LC_CTYPE: {row[3]}  "
                      f"区域提供者: {provider}  ICU 区域: {row[5]}")
            else:
                print("服务端: SQLite（本机演练通道）")

            tables = sorted(inspect(engine).get_table_names())
            print(f"表数量: {len(tables)}（含 alembic_version）")
            version = None
            if "alembic_version" in tables:
                version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
            print(f"迁移版本: {version or '（未迁移）'}")
            total = 0
            print("逐表行数:")
            for table in tables:
                count = conn.execute(text(f'SELECT count(*) FROM "{table}"')).scalar()
                total += int(count or 0)
                print(f"  {table:<22} {count}")
            print(f"行数合计: {total}")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
