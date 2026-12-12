"""名单导出与导入的角色控制：鉴权（EVT-09 桩）、字段授权/脱敏、导出记录 + 审计日志。"""
from __future__ import annotations

import csv
import io
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .importer import COOPERATION, ROSTER, log_audit
from .models import ExportRecord, Participation, Person

EXPORT_ROLE = "ops_editor"
# 导入分两类，权限分开：名单归运营编辑，合作记录归商务编辑（对齐订单「依赖与先后」）。
ROSTER_IMPORT_ROLE = "ops_editor"
COOPERATION_IMPORT_ROLE = "biz_editor"


class ExportDenied(PermissionError):
    """导出权限检查未通过。"""


class ImportDenied(PermissionError):
    """导入权限检查未通过。"""


class AuthzStub:
    """EVT-09 鉴权组件桩（导出 + 导入共用）。集成时替换为真实组件，接口保持不变。"""

    def __init__(self, *, export_roles: set[str] | None = None,
                 contact_fields: set[str] | None = None,
                 import_roles: dict[str, str] | None = None) -> None:
        self.export_roles = export_roles if export_roles is not None else {EXPORT_ROLE}
        self.contact_fields = contact_fields if contact_fields is not None else set()
        self.import_roles = (import_roles if import_roles is not None
                             else {ROSTER: ROSTER_IMPORT_ROLE,
                                   COOPERATION: COOPERATION_IMPORT_ROLE})

    def can_export_roster(self, actor: str, roles: set[str]) -> bool:
        return bool(roles & self.export_roles)

    def can_read_field(self, field: str) -> bool:
        return field in self.contact_fields

    # ---- 导入：名单限运营编辑，合作记录限商务编辑 -------------------------
    def can_import_roster(self, roles: set[str]) -> bool:
        return ROSTER_IMPORT_ROLE in (roles or set())

    def can_import_cooperation(self, roles: set[str]) -> bool:
        return COOPERATION_IMPORT_ROLE in (roles or set())

    def can_import(self, kind: str, roles: set[str]) -> bool:
        """按批次/模板种类分派到上面两个判断，接口层统一调用这里。"""
        if kind == ROSTER:
            return self.can_import_roster(roles)
        if kind == COOPERATION:
            return self.can_import_cooperation(roles)
        return False

    def required_import_role(self, kind: str) -> str | None:
        return self.import_roles.get(kind)


def mask_phone(value: str | None) -> str | None:
    if not value:
        return value
    digits = value.strip()
    if len(digits) <= 4:
        return "*" * len(digits)
    return digits[:3] + "*" * (len(digits) - 7 if len(digits) > 7 else 1) + digits[-4:]


def mask_email(value: str | None) -> str | None:
    if not value or "@" not in value:
        return value
    local, _, domain = value.partition("@")
    keep = local[:1]
    return f"{keep}{'*' * max(len(local) - 1, 1)}@{domain}"


def export_roster(session: Session, *, event_id: uuid.UUID, actor: str, roles: set[str],
                  fmt: str = "csv", status: str | None = None,
                  role: str | None = None, authz: AuthzStub | None = None) -> tuple[bytes, dict]:
    """按活动导出名单。返回 (文件字节, 元信息)。权限不足抛 ExportDenied 并写审计。"""
    authz = authz or AuthzStub()
    allowed = authz.can_export_roster(actor, roles)
    log_audit(
        session, actor, "roster.export", entity="event", entity_id=str(event_id),
        detail={"fmt": fmt, "roles": sorted(roles), "status": status, "role": role},
        allowed=allowed,
    )
    if not allowed:
        session.commit()
        raise ExportDenied("无导出权限：需要运营编辑角色（EVT-09 授权）")

    stmt = (
        select(Participation, Person)
        .join(Person, Person.id == Participation.person_id)
        .where(Participation.event_id == event_id, Participation.deleted_at.is_(None),
               Person.deleted_at.is_(None))
        .order_by(Person.name, Person.id)
    )
    if status:
        stmt = stmt.where(Participation.registration_status == status)
    records = list(session.execute(stmt))

    phone_ok = authz.can_read_field("phone")
    email_ok = authz.can_read_field("email")
    rows = []
    for participation, person in records:
        if role and role not in (participation.roles or []):
            continue
        rows.append(
            {
                "姓名": person.name,
                "身份": ",".join(participation.roles or []),
                "报名状态": participation.registration_status,
                "所在机构": person.org_name or "",
                "手机": person.phone if phone_ok else mask_phone(person.phone),
                "邮箱": person.email if email_ok else mask_email(person.email),
                "来源渠道": participation.source_channel or "",
                "来源记录号": participation.source_record_no or "",
            }
        )

    masked = not (phone_ok and email_ok)
    headers = ["姓名", "身份", "报名状态", "所在机构", "手机", "邮箱", "来源渠道", "来源记录号"]
    fmt = fmt.lower()
    if fmt == "xlsx":
        from openpyxl import Workbook

        wb = Workbook()
        ws = wb.active
        ws.title = "名单"
        ws.append(headers)
        for row in rows:
            ws.append([row[h] for h in headers])
        buf = io.BytesIO()
        wb.save(buf)
        payload = buf.getvalue()
    else:
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=headers)
        writer.writeheader()
        writer.writerows(rows)
        payload = buf.getvalue().encode("utf-8-sig")

    record = ExportRecord(
        event_id=event_id, actor=actor, fmt=fmt, masked=masked,
        filters={"status": status, "role": role},
        row_count=len(rows), created_at=datetime.now(timezone.utc),
    )
    session.add(record)
    session.flush()
    log_audit(
        session, actor, "roster.export.succeeded", entity="export_record",
        entity_id=str(record.id),
        detail={"rows": len(rows), "masked": masked, "fmt": fmt}, allowed=True,
    )
    session.commit()
    meta = {
        "export_id": str(record.id),
        "rows": len(rows),
        "masked": masked,
        "fields": {"phone": "masked" if not phone_ok else "full",
                   "email": "masked" if not email_ok else "full"},
    }
    return payload, meta
