"""演练数据（AC10）与备份恢复对账（AC9）。"""
from __future__ import annotations

import json
from datetime import date

import pytest
from sqlalchemy import func, select

import conftest as cf
from app import backup, seed as seed_mod
from app.models import Area, Benefit, Event, Participation, Person, Project, Round, Session, Task


def test_seed_creates_four_events_and_500_roster_rows(session):
    out = seed_mod.seed(session)
    session.commit()
    events = list(session.scalars(select(Event).where(Event.deleted_at.is_(None))))
    assert len(events) == 4
    assert out["roster_rows_created"] == 500
    assert sum(1 for e in events if e.date_tbd) == 1
    multi = [e for e in events if e.start_date and e.end_date and (e.end_date - e.start_date).days == 2]
    assert len(multi) == 1
    three_day = multi[0]
    areas = list(session.scalars(select(Area).where(Area.event_id == three_day.id)))
    assert len(areas) == 3
    sessions = list(session.scalars(select(Session).where(Session.event_id == three_day.id)))
    assert len(sessions) >= 2
    hosts = {e.cohosted for e in events}
    assert hosts == {True, False}

    persons = list(session.scalars(select(Person).where(Person.deleted_at.is_(None))))
    assert len(persons) == 500
    participations = list(session.scalars(select(Participation).where(Participation.deleted_at.is_(None))))
    assert len(participations) >= 500
    multi = [p for p in participations if len(p.roles) > 1]
    assert len(multi) == 143  # 名单按 7 组身份轮转，其中两组为多身份
    assert {"participant", "volunteer", "media"} <= {r for p in multi for r in p.roles}
    names = [p.name for p in persons]
    dup = {n for n in names if names.count(n) > 1}
    assert dup  # 含同名人员
    assert session.scalar(select(func.count()).select_from(Benefit)) >= 4
    assert session.scalar(select(func.count()).select_from(Task)) >= 12
    assert session.scalar(select(func.count()).select_from(Project)) >= 6
    assert session.scalar(select(func.count()).select_from(Round)) == 2


def test_seed_is_repeatable_and_idempotent(session):
    from app.models import Cooperation, Shift

    models = [Event, Person, Participation, Benefit, Task, Session, Cooperation, Shift, Project, Round]
    seed_mod.seed(session)
    session.commit()
    first = {m.__tablename__: session.scalar(select(func.count()).select_from(m)) for m in models}
    assert first["cooperation"] >= 4
    assert first["benefit"] >= 4
    assert first["task"] >= 12
    assert first["shift"] >= 4
    assert first["project"] >= 6
    assert first["round"] == 2
    out = seed_mod.seed(session)
    session.commit()
    second = {m.__tablename__: session.scalar(select(func.count()).select_from(m)) for m in models}
    assert out["roster_rows_created"] == 0
    assert first == second
    # 二次运行后每个表都没有新增行
    assert all(second[k] - first[k] == 0 for k in first)


@pytest.mark.skipif(cf.is_postgres_run(),
                    reason="PG 模式下的真库演练由 tests/test_pg_live.py 跑 pg_dump/pg_restore")
def test_backup_restore_drill_reconciles_counts(session, tmp_path, monkeypatch):
    """AC9：备份 → 恢复到新库 → 对账（名单/任务/权益数量一致），并落演练记录。"""
    seed_mod.seed(session)
    session.commit()
    db_file = tmp_path / "source.db"
    # 用测试引擎文件路径构造真实 sqlite 备份
    session.execute(select(1))
    url = session.get_bind().url
    source_url = str(url)
    report = backup.drill(source_url, report_dir=tmp_path)
    assert report["consistent"] is True
    assert report["diff"] == {"roster": 0, "task": 0, "benefit": 0}
    assert all(v > 0 for v in report["before"].values())
    saved = json.loads(open(report["report_file"], encoding="utf-8").read())
    assert saved["consistent"] is True
    assert saved["before"] == report["before"]


def test_reconcile_report_detects_mismatch():
    report = backup.reconcile_report({"roster": 500, "task": 12, "benefit": 4},
                                     {"roster": 498, "task": 12, "benefit": 4})
    assert report["consistent"] is False
    assert report["diff"]["roster"] == -2


def test_counts_scope_by_event(session):
    seed_mod.seed(session)
    session.commit()
    ev = session.scalar(select(Event).where(Event.code == "EVT-2026-01"))
    scoped = backup.counts(session, ev.id)
    total = backup.counts(session)
    assert 0 < scoped["roster"] < total["roster"]
    assert scoped["task"] > 0
