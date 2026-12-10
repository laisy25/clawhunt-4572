"""数据库层约束（AC5/AC6/AC7）：直接用 ORM/裸连接写库验证，不经过应用层判断。"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.models import (
    Area,
    Checkin,
    Event,
    Participation,
    Person,
    Round,
    Score,
    Session as EventSession,
)


def _person(session, name="演示甲") -> Person:
    p = Person(name=name, source_record_no=f"T-{uuid.uuid4().hex[:8]}", created_by="pytest")
    session.add(p)
    session.commit()
    return p


def test_participation_unique_per_event_person(session, event):
    person = _person(session)
    session.add(Participation(event_id=event.id, person_id=person.id, roles=["participant"]))
    session.commit()
    session.add(Participation(event_id=event.id, person_id=person.id, roles=["volunteer"]))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_participation_soft_deleted_can_be_recreated(session, event):
    """部分唯一索引只约束未删除行：软删后可重新登记。"""
    person = _person(session)
    first = Participation(event_id=event.id, person_id=person.id, roles=["participant"])
    session.add(first)
    session.commit()
    first.deleted_at = datetime.now(timezone.utc)
    session.commit()
    session.add(Participation(event_id=event.id, person_id=person.id, roles=["participant"]))
    session.commit()
    assert len(list(session.scalars(
        select(Participation).where(Participation.deleted_at.is_(None))))) == 1


def test_checkin_only_one_active_per_participation(session, event):
    person = _person(session)
    participation = Participation(event_id=event.id, person_id=person.id, roles=["participant"])
    session.add(participation)
    session.commit()
    session.add(Checkin(event_id=event.id, participation_id=participation.id, method="manual"))
    session.commit()
    session.add(Checkin(event_id=event.id, participation_id=participation.id, method="qr"))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()

    # 撤销旧签到（保留原因）后可再签
    active = session.scalar(
        select(Checkin).where(Checkin.participation_id == participation.id,
                              Checkin.revoked_at.is_(None)))
    active.revoked_at = datetime.now(timezone.utc)
    active.revoke_reason = "重复扫码，撤销"
    session.commit()
    session.add(Checkin(event_id=event.id, participation_id=participation.id, method="manual"))
    session.commit()
    actives = list(session.scalars(
        select(Checkin).where(Checkin.participation_id == participation.id,
                              Checkin.revoked_at.is_(None))))
    assert len(actives) == 1


def test_score_only_one_valid_per_judge_round_project(session, event):
    person = _person(session, "评委乙")
    from app.models import Project

    project = Project(name="项目甲", track="AI 应用")
    rnd = Round(event_id=event.id, track="AI 应用", name="初评", seq=1)
    session.add_all([project, rnd])
    session.commit()
    session.add(Score(round_id=rnd.id, project_id=project.id, judge_person_id=person.id,
                      value=80, is_valid=True, version=1))
    session.commit()
    # 修改评分：旧版本置为无效，新版本有效 → 允许
    old = session.scalar(select(Score).where(Score.is_valid.is_(True)))
    old.is_valid = False
    session.add(Score(round_id=rnd.id, project_id=project.id, judge_person_id=person.id,
                      value=90, is_valid=True, version=2))
    session.commit()
    assert session.scalar(select(Score).where(Score.is_valid.is_(True))).version == 2

    # 两条同时有效 → 拒绝
    session.add(Score(round_id=rnd.id, project_id=project.id, judge_person_id=person.id,
                      value=70, is_valid=True, version=3))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_session_cross_day_area_move_keeps_code(session, event):
    area_a = Area(event_id=event.id, code="A", name="主会场")
    area_b = Area(event_id=event.id, code="B", name="工坊区")
    session.add_all([area_a, area_b])
    session.commit()
    sess = EventSession(event_id=event.id, code="SES-001", title="工作坊",
                        held_date=date(2026, 3, 6), start_time=datetime(2026, 3, 6, 13, 0).time(),
                        end_time=datetime(2026, 3, 6, 16, 0).time(), area_id=area_a.id)
    session.add(sess)
    session.commit()
    original_id = sess.id

    # 跨日移场：同一行更新日期与场区，编号与主键都不变
    sess.held_date = date(2026, 3, 7)
    sess.area_id = area_b.id
    session.commit()

    row = session.get(EventSession, original_id)
    assert row.code == "SES-001"
    assert row.held_date == date(2026, 3, 7)
    assert row.area_id == area_b.id

    # 同一活动内环节编号唯一
    session.add(EventSession(event_id=event.id, code="SES-001", title="重复编号",
                             held_date=date(2026, 3, 7),
                             start_time=datetime(2026, 3, 7, 9, 0).time(),
                             end_time=datetime(2026, 3, 7, 10, 0).time()))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_event_dates_required_unless_tbd(session):
    """日期待定的活动可以留空；未标记待定时日期必填（CHECK 约束）。"""
    session.add(Event(code="EVT-T-TBD", name="待定", date_tbd=True))
    session.commit()
    session.add(Event(code="EVT-T-BAD", name="缺日期", date_tbd=False))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_event_code_unique_partial(session, event):
    session.add(Event(code=event.code, name="重复编号活动", date_tbd=True))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_soft_deleted_unique_keys_reusable(session, event):
    session.add(Event(code="EVT-T-DEL", name="将被删除", date_tbd=True))
    session.commit()
    ev = session.scalar(select(Event).where(Event.code == "EVT-T-DEL"))
    ev.deleted_at = datetime.now(timezone.utc)
    session.commit()
    session.add(Event(code="EVT-T-DEL", name="重建同编号", date_tbd=True))
    session.commit()
    alive = list(session.scalars(select(Event).where(Event.code == "EVT-T-DEL",
                                                     Event.deleted_at.is_(None))))
    assert len(alive) == 1


def test_shift_and_benefit_checks(session, event):
    from app.models import Benefit, Org, Shift

    org = Org(code="ORG-T", name="测试机构")
    session.add(org)
    session.commit()
    session.add(Benefit(code="BEN-T", event_id=event.id, provider_org_id=org.id,
                        receiver_org_id=org.id, title="展位", unit="个", quantity_planned=-1))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()

    now = datetime.now(timezone.utc)
    session.add(Shift(event_id=event.id, title="签到岗", starts_at=now,
                      ends_at=now - timedelta(hours=1)))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
