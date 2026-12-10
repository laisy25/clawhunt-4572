"""EVT-10 基线数据模型（SQLAlchemy 2.0 声明式）。

约定（与各单统一技术约定一致）：
- 所有业务表含 id(UUID) / created_at / created_by / updated_at / deleted_at；
- 单场活动数据带 event_id；时间存 UTC；金额以「分」存整数并带币种；
- 唯一性用数据库唯一约束或**部分唯一索引**（软删除行不占位），不只靠应用层判断。
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, time

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Time,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def _uuid4() -> uuid.UUID:
    return uuid.uuid4()


ALIVE = text("deleted_at IS NULL")


class TimestampMixin:
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=_uuid4)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_by: Mapped[str | None] = mapped_column(String(64))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ---------------------------------------------------------------- 活动/场区/环节
class Event(TimestampMixin, Base):
    """活动档案。日期待定的活动用 date_tbd 标记，start/end 可为空。"""

    __tablename__ = "event"

    code: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    host_org_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("org.id"))
    cohosted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    date_tbd: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Asia/Shanghai")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="draft")
    published_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    __table_args__ = (
        Index("uq_event_code", "code", unique=True, postgresql_where=ALIVE, sqlite_where=ALIVE),
        CheckConstraint(
            "date_tbd OR (start_date IS NOT NULL AND end_date IS NOT NULL)",
            name="ck_event_dates_present_unless_tbd",
        ),
        CheckConstraint("start_date IS NULL OR end_date IS NULL OR end_date >= start_date",
                        name="ck_event_date_order"),
    )


class Area(TimestampMixin, Base):
    __tablename__ = "area"

    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("event.id"), nullable=False)
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    capacity: Mapped[int | None] = mapped_column(Integer)

    __table_args__ = (
        Index("uq_area_event_code", "event_id", "code", unique=True,
              postgresql_where=ALIVE, sqlite_where=ALIVE),
    )


class Session(TimestampMixin, Base):
    """环节。唯一编号关联活动；跨日移场只更新 held_date / area_id，编号不变。"""

    __tablename__ = "session"

    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("event.id"), nullable=False)
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    held_date: Mapped[date] = mapped_column(Date, nullable=False)
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    end_time: Mapped[time] = mapped_column(Time, nullable=False)
    area_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("area.id"))
    guest_name: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="scheduled")

    __table_args__ = (
        Index("uq_session_event_code", "event_id", "code", unique=True,
              postgresql_where=ALIVE, sqlite_where=ALIVE),
        CheckConstraint("end_time > start_time", name="ck_session_time_order"),
    )


# ---------------------------------------------------------------- 机构/合作/权益
class Org(TimestampMixin, Base):
    __tablename__ = "org"

    code: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False, default="partner")
    contact_name: Mapped[str | None] = mapped_column(String(80))
    contact_phone: Mapped[str | None] = mapped_column(String(40))
    contact_email: Mapped[str | None] = mapped_column(String(120))

    __table_args__ = (
        Index("uq_org_code", "code", unique=True, postgresql_where=ALIVE, sqlite_where=ALIVE),
    )


class Cooperation(TimestampMixin, Base):
    """合作。机构跨活动复用，洽谈记录按活动隔离（同一机构在不同活动各有记录）。"""

    __tablename__ = "cooperation"

    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("event.id"), nullable=False)
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("org.id"), nullable=False)
    stage: Mapped[str] = mapped_column(String(24), nullable=False, default="negotiating")
    owner: Mapped[str | None] = mapped_column(String(80))
    negotiation_notes: Mapped[str | None] = mapped_column(Text)
    source_channel: Mapped[str | None] = mapped_column(String(40))
    source_record_no: Mapped[str | None] = mapped_column(String(80))

    __table_args__ = (
        Index("uq_cooperation_event_org", "event_id", "org_id", unique=True,
              postgresql_where=ALIVE, sqlite_where=ALIVE),
        Index("ix_cooperation_source", "source_channel", "source_record_no"),
    )


class Benefit(TimestampMixin, Base):
    """权益。编号关联提供方、接收方与计量单位，下挂多次交付与验收。"""

    __tablename__ = "benefit"

    code: Mapped[str] = mapped_column(String(60), nullable=False)
    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("event.id"), nullable=False)
    cooperation_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("cooperation.id"))
    provider_org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("org.id"), nullable=False)
    receiver_org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("org.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    unit: Mapped[str] = mapped_column(String(24), nullable=False, default="份")
    quantity_planned: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    amount_cents: Mapped[int | None] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="CNY")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="planned")

    __table_args__ = (
        Index("uq_benefit_code", "code", unique=True, postgresql_where=ALIVE, sqlite_where=ALIVE),
        CheckConstraint("quantity_planned >= 0", name="ck_benefit_qty_nonneg"),
    )


class BenefitDelivery(TimestampMixin, Base):
    __tablename__ = "benefit_delivery"

    benefit_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("benefit.id"), nullable=False)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    acceptance_status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(Text)


class AnnualAgreement(TimestampMixin, Base):
    """年度协议。通过分配明细关联多场活动。"""

    __tablename__ = "annual_agreement"

    code: Mapped[str] = mapped_column(String(60), nullable=False)
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("org.id"), nullable=False)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    amount_cents: Mapped[int | None] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="CNY")

    __table_args__ = (
        Index("uq_agreement_code", "code", unique=True, postgresql_where=ALIVE, sqlite_where=ALIVE),
    )


class AgreementAllocation(TimestampMixin, Base):
    __tablename__ = "agreement_allocation"

    agreement_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("annual_agreement.id"), nullable=False)
    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("event.id"), nullable=False)
    benefit_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("benefit.id"))
    amount_cents: Mapped[int | None] = mapped_column(Integer)
    note: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        Index("uq_allocation_agreement_event", "agreement_id", "event_id", unique=True,
              postgresql_where=ALIVE, sqlite_where=ALIVE),
    )


# ---------------------------------------------------------------- 人员/参与/签到
class Person(TimestampMixin, Base):
    """人员。同名允许存在（不自动合并的依据），由来源记录号或人工核对区分。"""

    __tablename__ = "person"

    name: Mapped[str] = mapped_column(String(80), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(40))
    email: Mapped[str | None] = mapped_column(String(120))
    org_name: Mapped[str | None] = mapped_column(String(200))
    source_channel: Mapped[str | None] = mapped_column(String(40))
    source_record_no: Mapped[str | None] = mapped_column(String(80))

    __table_args__ = (
        Index("ix_person_name", "name"),
        Index("ix_person_source", "source_channel", "source_record_no"),
    )


PARTICIPATION_STATUSES = ("pending", "confirmed", "cancelled", "waitlist")


class Participation(TimestampMixin, Base):
    """参与记录。每个「活动＋人员」只有一条（部分唯一索引），身份可多种。"""

    __tablename__ = "participation"

    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("event.id"), nullable=False)
    person_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("person.id"), nullable=False)
    roles: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    registration_status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    source_channel: Mapped[str | None] = mapped_column(String(40))
    source_record_no: Mapped[str | None] = mapped_column(String(80))

    __table_args__ = (
        Index("uq_participation_event_person", "event_id", "person_id", unique=True,
              postgresql_where=ALIVE, sqlite_where=ALIVE),
        CheckConstraint(
            "registration_status IN ('pending','confirmed','cancelled','waitlist')",
            name="ck_participation_status",
        ),
    )


class Checkin(TimestampMixin, Base):
    """签到流水。撤销保留原因与时间；同一参与记录同时只有一条有效签到。"""

    __tablename__ = "checkin"

    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("event.id"), nullable=False)
    participation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("participation.id"), nullable=False)
    checked_in_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                    server_default=func.now())
    method: Mapped[str] = mapped_column(String(24), nullable=False, default="manual")
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoke_reason: Mapped[str | None] = mapped_column(String(200))

    __table_args__ = (
        Index(
            "uq_checkin_active_participation",
            "participation_id",
            unique=True,
            postgresql_where=text("revoked_at IS NULL AND deleted_at IS NULL"),
            sqlite_where=text("revoked_at IS NULL AND deleted_at IS NULL"),
        ),
        CheckConstraint("revoked_at IS NULL OR revoke_reason IS NOT NULL",
                        name="ck_checkin_revoke_reason"),
    )


# ---------------------------------------------------------------- 任务/班次/物料/素材/宣发
class Task(TimestampMixin, Base):
    __tablename__ = "task"

    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("event.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="todo")
    owner: Mapped[str | None] = mapped_column(String(80))
    due_date: Mapped[date | None] = mapped_column(Date)


class Shift(TimestampMixin, Base):
    __tablename__ = "shift"

    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("event.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    area_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("area.id"))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    headcount: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    __table_args__ = (
        CheckConstraint("ends_at > starts_at", name="ck_shift_time_order"),
    )


class Material(TimestampMixin, Base):
    __tablename__ = "material"

    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("event.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    provider_org_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("org.id"))
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unit: Mapped[str] = mapped_column(String(24), nullable=False, default="件")

    __table_args__ = (
        CheckConstraint("quantity >= 0", name="ck_material_qty_nonneg"),
    )


class Asset(TimestampMixin, Base):
    __tablename__ = "asset"

    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("event.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    url: Mapped[str | None] = mapped_column(String(500))
    kind: Mapped[str] = mapped_column(String(24), nullable=False, default="image")

    __table_args__ = (
        UniqueConstraint("event_id", "name", "version", name="uq_asset_version"),
    )


class Post(TimestampMixin, Base):
    """宣发排期。一个选题可有多条渠道排期，每条关联活动、账号、素材版本与发布回执。"""

    __tablename__ = "post"

    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("event.id"), nullable=False)
    topic: Mapped[str] = mapped_column(String(200), nullable=False)
    channel: Mapped[str] = mapped_column(String(40), nullable=False)
    account: Mapped[str] = mapped_column(String(80), nullable=False)
    asset_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("asset.id"))
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    receipt_url: Mapped[str | None] = mapped_column(String(500))
    benefit_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("benefit.id"))

    __table_args__ = (
        UniqueConstraint("event_id", "topic", "channel", "account", name="uq_post_slot"),
    )


# ---------------------------------------------------------------- 项目/轮次/评分
class Project(TimestampMixin, Base):
    __tablename__ = "project"

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    track: Mapped[str] = mapped_column(String(80), nullable=False)
    team_name: Mapped[str | None] = mapped_column(String(200))
    summary: Mapped[str | None] = mapped_column(Text)


class ProjectEntry(TimestampMixin, Base):
    """参赛记录：项目与活动、赛道的关联。"""

    __tablename__ = "project_entry"

    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("event.id"), nullable=False)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("project.id"), nullable=False)
    track: Mapped[str] = mapped_column(String(80), nullable=False)

    __table_args__ = (
        Index("uq_project_entry", "event_id", "project_id", unique=True,
              postgresql_where=ALIVE, sqlite_where=ALIVE),
    )


class Round(TimestampMixin, Base):
    __tablename__ = "round"

    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("event.id"), nullable=False)
    track: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    __table_args__ = (
        Index("uq_round_event_track_seq", "event_id", "track", "seq", unique=True,
              postgresql_where=ALIVE, sqlite_where=ALIVE),
    )


class Score(TimestampMixin, Base):
    """评分。同一评委同一轮次同一项目只有一条有效评分；修改保留原版本。"""

    __tablename__ = "score"

    round_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("round.id"), nullable=False)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("project.id"), nullable=False)
    judge_person_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("person.id"), nullable=False)
    value: Mapped[int] = mapped_column(Integer, nullable=False)
    comment: Mapped[str | None] = mapped_column(Text)
    is_valid: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    __table_args__ = (
        Index(
            "uq_score_active",
            "round_id",
            "project_id",
            "judge_person_id",
            unique=True,
            postgresql_where=text("is_valid AND deleted_at IS NULL"),
            sqlite_where=text("is_valid AND deleted_at IS NULL"),
        ),
        CheckConstraint("value BETWEEN 0 AND 100", name="ck_score_range"),
    )


# ---------------------------------------------------------------- 导入/导出/审计
class ImportBatch(TimestampMixin, Base):
    __tablename__ = "import_batch"

    kind: Mapped[str] = mapped_column(String(24), nullable=False)  # roster | cooperation
    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("event.id"), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="previewed")
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    new_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    update_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duplicate_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class ImportRow(TimestampMixin, Base):
    __tablename__ = "import_row"

    batch_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("import_batch.id"), nullable=False)
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    action: Mapped[str] = mapped_column(String(24), nullable=False)  # new|update|duplicate|error
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    message: Mapped[str | None] = mapped_column(String(500))
    target_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True))

    __table_args__ = (
        UniqueConstraint("batch_id", "line_no", name="uq_import_row_line"),
    )


class ExportRecord(TimestampMixin, Base):
    __tablename__ = "export_record"

    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("event.id"), nullable=False)
    actor: Mapped[str] = mapped_column(String(80), nullable=False)
    fmt: Mapped[str] = mapped_column(String(8), nullable=False)
    masked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    filters: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class AuditLog(TimestampMixin, Base):
    __tablename__ = "audit_log"

    actor: Mapped[str] = mapped_column(String(80), nullable=False)
    action: Mapped[str] = mapped_column(String(60), nullable=False)
    entity: Mapped[str | None] = mapped_column(String(60))
    entity_id: Mapped[str | None] = mapped_column(String(64))
    detail: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    allowed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
