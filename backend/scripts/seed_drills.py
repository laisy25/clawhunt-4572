"""演练数据生成 CLI：python -m scripts.seed_drills [--roster 500]"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy.orm import Session  # noqa: E402

from app.db import get_engine  # noqa: E402
from app.seed import seed  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="生成 EVT-10 演练数据（全部虚构、可重复运行）")
    parser.add_argument("--roster", type=int, default=500, help="名单行数，默认 500")
    args = parser.parse_args()
    engine = get_engine()
    with Session(engine) as session:
        out = seed(session, roster_total=args.roster)
    print(out)


if __name__ == "__main__":
    main()
