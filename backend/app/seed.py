"""演练数据生成：四场活动 + 500 条名单 + 合作/权益/任务/班次/项目，全部虚构、可重复运行。

幂等键：活动 code、人员 source_record_no、合作 (event, org)、权益 code、任务 (event, title)、
班次 (event, title, starts_at)、项目 name、轮次 (event, track, seq)、评分 (round, project, judge)。
"""
from __future__ import annotations

import random
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import (
    Area,
    Asset,
    Benefit,
    Checkin,
    Cooperation,
    Event,
    Material,
    Org,
    Participation,
    Person,
    Post,
    Project,
    ProjectEntry,
    Round,
    Score,
    Session as EventSession,
    Shift,
    Task,
)

ROSTER_TOTAL = 500
SEED_VERSION = "2026-03-v1"

SURNAMES = "赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜"
GIVEN = ["晓舟", "一诺", "子墨", "思远", "雨桐", "天翊", "若溪", "明轩", "书宁", "嘉禾",
         "亦航", "语晨", "南星", "岚清", "梓卿", "知白", "文澜", "沐阳", "清和", "望舒"]
ORGS = ["澄海创意社", "青梧科技", "北屿设计", "拾光文化", "木棉实验室", "云栖工厂",
        "野火社区", "季风学院", "陆离影业", "白鹭基金会"]
TRACKS = ["AI 应用", "硬件创客", "社会创新"]
CHANNELS = ["feishu", "manual", "partner"]


def _now() -> datetime:
    return datetime(2026, 1, 5, 2, 0, tzinfo=timezone.utc)


def _event(session: Session, code: str, **kwargs) -> Event:
    event = session.scalar(select(Event).where(Event.code == code, Event.deleted_at.is_(None)))
    if event:
        return event
    event = Event(code=code, created_by="seed", **kwargs)
    session.add(event)
    session.flush()
    return event


def _area(session: Session, event: Event, code: str, name: str, capacity: int) -> Area:
    area = session.scalar(
        select(Area).where(Area.event_id == event.id, Area.code == code, Area.deleted_at.is_(None))
    )
    if area:
        return area
    area = Area(event_id=event.id, code=code, name=name, capacity=capacity, created_by="seed")
    session.add(area)
    session.flush()
    return area


def _org(session: Session, name: str, kind: str = "partner") -> Org:
    org = session.scalar(select(Org).where(Org.name == name, Org.deleted_at.is_(None)))
    if org:
        return org
    digits = abs(hash(name)) % 10000
    org = Org(code=f"ORG-S{digits:04d}", name=name, kind=kind, created_by="seed")
    session.add(org)
    session.flush()
    return org


def seed(session: Session, roster_total: int = ROSTER_TOTAL) -> dict:
    rng = random.Random(45720)
    created: dict[str, int] = {}

    host = _org(session, "白鹭基金会", "host")
    cohost = _org(session, "季风学院", "cohost")

    e1 = _event(session, "EVT-2026-01", name="春季多日工作坊", host_org_id=host.id, cohosted=False,
                start_date=date(2026, 3, 5), end_date=date(2026, 3, 7), timezone="Asia/Shanghai",
                status="published", published_version=3)
    e2 = _event(session, "EVT-2026-02", name="城市黑客松（协办）", host_org_id=cohost.id, cohosted=True,
                start_date=date(2026, 4, 11), end_date=date(2026, 4, 12), timezone="Asia/Shanghai",
                status="published", published_version=2)
    e3 = _event(session, "EVT-2026-03", name="秋季品牌日活动（日期待定）", host_org_id=host.id,
                cohosted=False, date_tbd=True, timezone="Asia/Shanghai", status="draft",
                published_version=0)
    e4 = _event(session, "EVT-2026-04", name="社区共创日（协办）", host_org_id=cohost.id, cohosted=True,
                start_date=date(2026, 6, 20), end_date=date(2026, 6, 20), timezone="Asia/Shanghai",
                status="published", published_version=1)
    events = [e1, e2, e3, e4]
    created["events"] = len(events)
    created["date_tbd_events"] = 1 if e3.date_tbd else 0

    areas: list[Area] = []
    for code, name, cap in [("A", "主会场", 180), ("B", "工坊区", 60), ("C", "展区", 120)]:
        areas.append(_area(session, e1, code, name, cap))
        areas.append(_area(session, e2, code, f"{name}（协办）", cap))
    created["areas"] = len(areas)

    # 环节：e1 有一条跨日移场的环节（编号不变，只改日期与场区）
    sessions_spec = [
        (e1, "SES-001", "开场与年度回顾", date(2026, 3, 5), time(9, 30), time(10, 30), areas[0], "林岚"),
        (e1, "SES-002", "多日协作工作坊", date(2026, 3, 6), time(13, 0), time(16, 0), areas[1], "沈青"),
        (e2, "SES-101", "赛题发布", date(2026, 4, 11), time(9, 0), time(9, 40), areas[3], "周予"),
    ]
    for event, code, title, d, st, et, area, guest in sessions_spec:
        exists = session.scalar(
            select(EventSession).where(EventSession.event_id == event.id,
                                       EventSession.code == code,
                                       EventSession.deleted_at.is_(None))
        )
        if not exists:
            session.add(EventSession(event_id=event.id, code=code, title=title, held_date=d,
                                     start_time=st, end_time=et, area_id=area.id,
                                     guest_name=guest, created_by="seed"))
    session.flush()

    # 名单：500 条，含多身份与同名人员（同名不同来源记录号，属两个真实个体）
    participant_orgs = [_org(session, name) for name in ORGS]
    existing = int(session.scalar(
        select(func.count()).select_from(Participation).where(
            Participation.event_id == e1.id,
            Participation.source_record_no == "SEED-R-0001",
            Participation.deleted_at.is_(None),
        )) or 0
    )
    made = 0
    if not existing:
        roles_pool = [["participant"], ["participant", "volunteer"], ["judge"], ["staff"], ["guest"],
                      ["participant", "media"], ["volunteer"]]
        names: list[str] = []
        for i in range(roster_total):
            surname = SURNAMES[i % len(SURNAMES)]
            given = GIVEN[(i * 7) % len(GIVEN)]
            names.append(surname + given)
        # 同名人员：取最后两位改成与第 6 位同名不同号（演示"同名不自动合并"）
        # 用 len 兜底：--roster 小于 3 时不会越界（原实现写死 480/481，小样本会 IndexError）
        if len(names) >= 3:
            names[-2] = names[5 % len(names)]
            names[-1] = names[5 % len(names)]
        for i, name in enumerate(names, start=1):
            record_no = f"SEED-R-{i:04d}"
            person = session.scalar(
                select(Person).where(Person.source_record_no == record_no, Person.deleted_at.is_(None))
            )
            if person is None:
                person = Person(
                    name=name,
                    phone=f"139{1000 + i:08d}",
                    email=f"demo{i:04d}@example.test",
                    org_name=participant_orgs[i % len(participant_orgs)].name,
                    source_channel="feishu",
                    source_record_no=record_no,
                    created_by="seed",
                )
                session.add(person)
                session.flush()
            event = events[i % len(events)] if i % 17 else e1
            dedupe = session.scalar(
                select(Participation).where(Participation.event_id == event.id,
                                            Participation.person_id == person.id,
                                            Participation.deleted_at.is_(None))
            )
            if dedupe is None:
                session.add(Participation(
                    event_id=event.id, person_id=person.id,
                    roles=roles_pool[i % len(roles_pool)],
                    registration_status=["confirmed", "pending", "waitlist"][i % 3],
                    source_channel="feishu", source_record_no=record_no, created_by="seed",
                ))
                made += 1
        session.flush()
    created["persons"] = int(session.scalar(
        select(func.count()).select_from(Person).where(Person.deleted_at.is_(None))) or 0)
    created["participations"] = int(session.scalar(
        select(func.count()).select_from(Participation).where(Participation.deleted_at.is_(None))) or 0)

    # 签到：给 e1 部分参与记录签到，含一条撤销后重签（验证"同时只有一条有效签到"）
    confirmed = list(session.scalars(
        select(Participation).where(Participation.event_id == e1.id,
                                    Participation.registration_status == "confirmed",
                                    Participation.deleted_at.is_(None)).limit(20)
    ))
    for idx, p in enumerate(confirmed[:6]):
        has = session.scalar(select(Checkin).where(Checkin.participation_id == p.id).limit(1))
        if has:
            continue
        session.add(Checkin(event_id=e1.id, participation_id=p.id, method="manual",
                            created_by="seed"))
        if idx == 0:
            revoked = Checkin(event_id=e1.id, participation_id=p.id, method="manual",
                              revoked_at=_now(), revoke_reason="误操作重复签到", created_by="seed")
            session.add(revoked)
    session.flush()

    # 合作与权益（机构跨活动复用，洽谈记录按活动隔离）
    for idx, event in enumerate(events, start=1):
        org = participant_orgs[idx % len(participant_orgs)]
        coop = session.scalar(
            select(Cooperation).where(Cooperation.event_id == event.id, Cooperation.org_id == org.id,
                                      Cooperation.deleted_at.is_(None))
        )
        if coop is None:
            coop = Cooperation(
                event_id=event.id, org_id=org.id,
                stage=["negotiating", "confirmed", "signed"][idx % 3],
                owner="商务甲" if idx % 2 else "商务乙",
                negotiation_notes=f"{event.code} 首次洽谈：置换展位与渠道曝光",
                source_channel="partner", source_record_no=f"SEED-C-{idx:04d}", created_by="seed",
            )
            session.add(coop)
            session.flush()
        benefit_code = f"BEN-{event.code}-{idx:02d}"
        benefit = session.scalar(
            select(Benefit).where(Benefit.code == benefit_code, Benefit.deleted_at.is_(None))
        )
        if benefit is None:
            session.add(Benefit(
                code=benefit_code, event_id=event.id, cooperation_id=coop.id,
                provider_org_id=org.id, receiver_org_id=host.id if idx % 2 else cohost.id,
                title="现场展位", unit="个", quantity_planned=2 + idx % 3,
                amount_cents=120000 + idx * 1000, currency="CNY", status="planned", created_by="seed",
            ))
    session.flush()

    # 任务、班次、物料、素材、宣发排期
    for idx, event in enumerate(events, start=1):
        for t_idx in range(1, 4):
            title = f"{event.code} 任务-{t_idx}"
            exists = session.scalar(
                select(Task).where(Task.event_id == event.id, Task.title == title,
                                   Task.deleted_at.is_(None))
            )
            if not exists:
                session.add(Task(event_id=event.id, title=title,
                                 status=["todo", "doing", "done"][t_idx % 3],
                                 owner=f"执行{idx}", created_by="seed"))
        shift_title = f"{event.code} 签到岗"
        starts = datetime(2026, 3, 5, 1, 0, tzinfo=timezone.utc) + timedelta(days=idx)
        exists = session.scalar(
            select(Shift).where(Shift.event_id == event.id, Shift.title == shift_title,
                                Shift.starts_at == starts, Shift.deleted_at.is_(None))
        )
        if not exists:
            session.add(Shift(event_id=event.id, title=shift_title, area_id=areas[0].id,
                              starts_at=starts, ends_at=starts + timedelta(hours=4),
                              headcount=2, created_by="seed"))
        material_name = f"{event.code} 胸卡"
        exists = session.scalar(
            select(Material).where(Material.event_id == event.id, Material.name == material_name,
                                   Material.deleted_at.is_(None))
        )
        if not exists:
            session.add(Material(event_id=event.id, name=material_name, provider_org_id=host.id,
                                 quantity=300, unit="张", created_by="seed"))
        asset = session.scalar(
            select(Asset).where(Asset.event_id == event.id, Asset.name == f"{event.code} 主视觉",
                                Asset.version == 1, Asset.deleted_at.is_(None))
        )
        if asset is None:
            asset = Asset(event_id=event.id, name=f"{event.code} 主视觉", version=1,
                          url=f"https://example.test/assets/{event.code}.png", created_by="seed")
            session.add(asset)
            session.flush()
        for channel in ("wechat", "weibo"):
            exists = session.scalar(
                select(Post).where(Post.event_id == event.id, Post.topic == f"{event.code} 招募",
                                   Post.channel == channel, Post.account == "官方号",
                                   Post.deleted_at.is_(None))
            )
            if not exists:
                session.add(Post(event_id=event.id, topic=f"{event.code} 招募", channel=channel,
                                 account="官方号", asset_id=asset.id,
                                 scheduled_at=_now() + timedelta(days=idx), created_by="seed"))
    session.flush()

    # 项目 / 轮次 / 评分（含一次评分改版：旧版本作废，保留版本号）
    judge = session.scalar(select(Person).where(Person.deleted_at.is_(None)).limit(1))
    for idx in range(6):
        name = f"参赛项目-{idx + 1:02d}"
        project = session.scalar(select(Project).where(Project.name == name, Project.deleted_at.is_(None)))
        if project is None:
            project = Project(name=name, track=TRACKS[idx % len(TRACKS)], team_name=f"队伍{idx + 1}",
                              summary="虚构演示项目", created_by="seed")
            session.add(project)
            session.flush()
        entry = session.scalar(
            select(ProjectEntry).where(ProjectEntry.event_id == e2.id, ProjectEntry.project_id == project.id,
                                       ProjectEntry.deleted_at.is_(None))
        )
        if entry is None:
            session.add(ProjectEntry(event_id=e2.id, project_id=project.id,
                                     track=TRACKS[idx % len(TRACKS)], created_by="seed"))
    session.flush()
    for seq, label in ((1, "初评"), (2, "终评")):
        rnd = session.scalar(
            select(Round).where(Round.event_id == e2.id, Round.track == TRACKS[0], Round.seq == seq,
                                Round.deleted_at.is_(None))
        )
        if rnd is None:
            session.add(Round(event_id=e2.id, track=TRACKS[0], name=label, seq=seq, created_by="seed"))
    session.flush()
    rnd = session.scalar(select(Round).where(Round.event_id == e2.id, Round.seq == 1,
                                             Round.deleted_at.is_(None)))
    projects = list(session.scalars(select(Project).where(Project.deleted_at.is_(None))))
    if rnd and judge:
        for project in projects[:3]:
            exists = session.scalar(
                select(Score).where(Score.round_id == rnd.id, Score.project_id == project.id,
                                    Score.judge_person_id == judge.id, Score.is_valid.is_(True),
                                    Score.deleted_at.is_(None))
            )
            if not exists:
                session.add(Score(round_id=rnd.id, project_id=project.id,
                                  judge_person_id=judge.id, value=80, comment="初版评分",
                                  is_valid=False, version=1, created_by="seed"))
                session.add(Score(round_id=rnd.id, project_id=project.id,
                                  judge_person_id=judge.id, value=88, comment="复核后调整",
                                  is_valid=True, version=2, created_by="seed"))
    session.flush()
    session.commit()

    created["seed_version"] = SEED_VERSION
    created["roster_rows_created"] = made
    return created
