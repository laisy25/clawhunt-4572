"""导入管线：名单 / 合作记录两类模板，xlsx 与 csv（含飞书表格导出）。

流程：upload → preview（新增 / 更新 / 疑似重复 / 错误）→ confirm（逐行回执）→ retry（只重试失败行）。

匹配规则：
1. 优先用「来源记录号」匹配已有记录（命中即更新，不新增）；
2. 没有来源记录号时，同名只做提示、不自动合并，转为疑似重复进入人工核对；
3. 同一文件重复导入，新增数必然为 0（来源记录号已落库）。
"""
from __future__ import annotations

import csv
import hashlib
import io
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import (
    AuditLog,
    Benefit,
    Cooperation,
    ImportBatch,
    ImportRow,
    Org,
    Participation,
    Person,
)

ROSTER = "roster"
COOPERATION = "cooperation"

ROSTER_ALIASES = {
    "来源记录号": "source_record_no",
    "记录号": "source_record_no",
    "姓名": "name",
    "名字": "name",
    "手机": "phone",
    "手机号": "phone",
    "联系电话": "phone",
    "邮箱": "email",
    "邮件": "email",
    "所在机构": "org_name",
    "机构": "org_name",
    "身份": "roles",
    "报名状态": "registration_status",
    "状态": "registration_status",
    "来源渠道": "source_channel",
}
COOP_ALIASES = {
    "来源记录号": "source_record_no",
    "记录号": "source_record_no",
    "机构名称": "org_name",
    "机构": "org_name",
    "机构编号": "org_code",
    "合作阶段": "stage",
    "阶段": "stage",
    "洽谈负责人": "owner",
    "洽谈备注": "negotiation_notes",
    "权益编号": "benefit_code",
    "权益名称": "benefit_title",
    "权益单位": "benefit_unit",
    "权益数量": "benefit_quantity",
    "来源渠道": "source_channel",
}
ALIASES = {ROSTER: ROSTER_ALIASES, COOPERATION: COOP_ALIASES}
CANON_TO_ALIAS = {
    kind: {canon: alias for alias, canon in table.items()} for kind, table in ALIASES.items()
}

ROLES = {"participant", "volunteer", "judge", "staff", "guest", "media"}
ROLE_LABELS = {
    "参与者": "participant",
    "参赛者": "participant",
    "观众": "participant",
    "志愿者": "volunteer",
    "评委": "judge",
    "工作人员": "staff",
    "嘉宾": "guest",
    "媒体": "media",
}
STATUSES = {"pending", "confirmed", "cancelled", "waitlist"}
STATUS_LABELS = {
    "待审核": "pending",
    "待确认": "pending",
    "已确认": "confirmed",
    "已取消": "cancelled",
    "候补": "waitlist",
}
STAGES = {"negotiating", "confirmed", "signed", "declined"}
STAGE_LABELS = {
    "洽谈中": "negotiating",
    "已确认": "confirmed",
    "已签约": "signed",
    "已婉拒": "declined",
}
PHONE_RE = re.compile(r"^[0-9+\- ]{5,20}$")


class ImportParseError(ValueError):
    """文件整体不可解析（编码、缺少表头）。"""


@dataclass
class Parsed:
    rows: list[dict] = field(default_factory=list)
    sha256: str = ""
    format: str = ""

    @property
    def count(self) -> int:
        return len(self.rows)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical(kind: str, raw: dict) -> dict:
    table = ALIASES[kind]
    out: dict = {}
    for key, value in raw.items():
        if key is None:
            continue
        canon = table.get(str(key).strip())
        if not canon:
            continue
        out[canon] = value
    return out


def _decode_csv(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ImportParseError("CSV 编码无法识别，请另存为 UTF-8 后重试")


def parse_file(filename: str, data: bytes) -> Parsed:
    """按扩展名解析 xlsx / csv，返回统一字段名的行列表。"""
    name = (filename or "upload.csv").lower()
    is_xlsx = name.endswith((".xlsx", ".xlsm")) or data[:2] == b"PK"
    parsed = Parsed(sha256=_sha256(data))
    if is_xlsx:
        from openpyxl import load_workbook

        try:
            wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception as exc:  # 损坏的工作簿
            raise ImportParseError(f"xlsx 无法读取：{exc}") from exc
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
        wb.close()
        if not rows:
            raise ImportParseError("xlsx 没有内容")
        header = [str(c).strip() if c is not None else "" for c in rows[0]]
        for values in rows[1:]:
            if values is None or all(v in (None, "") for v in values):
                continue
            parsed.rows.append(
                {
                    alias: values[i] if i < len(values) else None
                    for i, alias in enumerate(header)
                    if alias
                }
            )
        parsed.format = "xlsx"
    else:
        text = _decode_csv(data)
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames:
            raise ImportParseError("CSV 缺少表头")
        for row in reader:
            if row and any((v or "").strip() for v in row.values() if isinstance(v, str)):
                parsed.rows.append({(k or "").strip(): v for k, v in row.items()})
        parsed.format = "csv"
    if not parsed.rows:
        raise ImportParseError("文件里没有数据行")
    return parsed


def _text(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        return str(value).strip()
    out = str(value).strip()
    return out or None


def _normalize_roles(value) -> tuple[list[str], str | None]:
    if isinstance(value, (list, tuple, set)):
        parts = [str(p).strip() for p in value if str(p).strip()]
    else:
        raw = _text(value)
        if not raw:
            return ["participant"], None
        parts = [p.strip() for p in re.split(r"[,，/、|;；]", raw) if p.strip()]
    roles: list[str] = []
    for part in parts:
        token = part.lower()
        if token in ROLES:
            roles.append(token)
        elif part in ROLE_LABELS:
            roles.append(ROLE_LABELS[part])
        else:
            return [], f"身份值非法：{part}"
    return sorted(set(roles)), None


def _normalize_status(value) -> tuple[str | None, str | None]:
    raw = _text(value)
    if not raw:
        return "pending", None
    token = raw.lower()
    if token in STATUSES:
        return token, None
    if raw in STATUS_LABELS:
        return STATUS_LABELS[raw], None
    return None, f"报名状态值非法：{raw}"


def validate_row(kind: str, raw: dict, line_no: int) -> dict:
    """把一行原始数据规范化为业务字段，返回 {data, errors}。"""
    canon = _canonical(kind, raw)
    errors: list[str] = []
    data: dict = {
        "line_no": line_no,
        "source_record_no": _text(canon.get("source_record_no")),
        "source_channel": _text(canon.get("source_channel")),
    }
    if kind == ROSTER:
        name = _text(canon.get("name"))
        if not name:
            errors.append("缺少必填项：姓名")
        phone = _text(canon.get("phone"))
        if phone and not PHONE_RE.match(phone):
            errors.append(f"手机号格式非法：{phone}")
        roles, role_err = _normalize_roles(canon.get("roles"))
        if role_err:
            errors.append(role_err)
        status, status_err = _normalize_status(canon.get("registration_status"))
        if status_err:
            errors.append(status_err)
        data.update(
            name=name,
            phone=phone,
            email=_text(canon.get("email")),
            org_name=_text(canon.get("org_name")),
            roles=roles,
            registration_status=status,
        )
    else:
        org_name = _text(canon.get("org_name"))
        if not org_name:
            errors.append("缺少必填项：机构名称")
        stage_raw = _text(canon.get("stage"))
        stage = "negotiating"
        if stage_raw:
            token = stage_raw.lower()
            if token in STAGES:
                stage = token
            elif stage_raw in STAGE_LABELS:
                stage = STAGE_LABELS[stage_raw]
            else:
                errors.append(f"合作阶段值非法：{stage_raw}")
        qty_raw = _text(canon.get("benefit_quantity"))
        qty = None
        if qty_raw:
            try:
                qty = int(float(qty_raw))
            except ValueError:
                errors.append(f"权益数量不是整数：{qty_raw}")
            if qty is not None and qty < 0:
                errors.append("权益数量不能为负")
        data.update(
            org_name=org_name,
            org_code=_text(canon.get("org_code")),
            stage=stage,
            owner=_text(canon.get("owner")),
            negotiation_notes=_text(canon.get("negotiation_notes")),
            benefit_code=_text(canon.get("benefit_code")),
            benefit_title=_text(canon.get("benefit_title")),
            benefit_unit=_text(canon.get("benefit_unit")) or "份",
            benefit_quantity=qty or 0,
        )
    data["errors"] = errors
    return data


# ---------------------------------------------------------------- 匹配与预览
def _find_participation(session: Session, event_id: uuid.UUID, record_no: str | None,
                        name: str | None) -> Participation | None:
    if record_no:
        hit = session.scalar(
            select(Participation).where(
                Participation.event_id == event_id,
                Participation.source_record_no == record_no,
                Participation.deleted_at.is_(None),
            )
        )
        if hit:
            return hit
        person = session.scalar(
            select(Person).where(Person.source_record_no == record_no, Person.deleted_at.is_(None))
        )
        if person:
            return session.scalar(
                select(Participation).where(
                    Participation.event_id == event_id,
                    Participation.person_id == person.id,
                    Participation.deleted_at.is_(None),
                )
            )
    if name:
        person = session.scalar(
            select(Person).where(Person.name == name, Person.deleted_at.is_(None))
        )
        if person:
            return session.scalar(
                select(Participation).where(
                    Participation.event_id == event_id,
                    Participation.person_id == person.id,
                    Participation.deleted_at.is_(None),
                )
            )
    return None


def _find_cooperation(session: Session, event_id: uuid.UUID, org_name: str | None,
                      record_no: str | None) -> Cooperation | None:
    if record_no:
        hit = session.scalar(
            select(Cooperation).where(
                Cooperation.event_id == event_id,
                Cooperation.source_record_no == record_no,
                Cooperation.deleted_at.is_(None),
            )
        )
        if hit:
            return hit
    if org_name:
        org = session.scalar(select(Org).where(Org.name == org_name, Org.deleted_at.is_(None)))
        if org:
            return session.scalar(
                select(Cooperation).where(
                    Cooperation.event_id == event_id,
                    Cooperation.org_id == org.id,
                    Cooperation.deleted_at.is_(None),
                )
            )
    return None


def classify(session: Session, kind: str, event_id: uuid.UUID, row: dict) -> tuple[str, str, uuid.UUID | None]:
    """返回 (action, message, target_id)。action ∈ new|update|duplicate|error。"""
    if row["errors"]:
        return "error", "；".join(row["errors"]), None
    if kind == ROSTER:
        existing = _find_participation(session, event_id, row["source_record_no"], None)
        if existing and row["source_record_no"]:
            return "update", "来源记录号命中，更新原记录", existing.id
        if row["source_record_no"]:
            return "new", "来源记录号未命中，新增", None
        same_name = session.scalar(
            select(Person).where(Person.name == row["name"], Person.deleted_at.is_(None))
        )
        if same_name:
            return "duplicate", f"同名人员（{row['name']}）且无来源记录号，不自动合并，转人工核对", same_name.id
        return "new", "无来源记录号且无同名，新增", None
    existing = _find_cooperation(session, event_id, row["org_name"], row["source_record_no"])
    if existing:
        return "update", "机构在同一活动已有合作记录，更新该记录", existing.id
    return "new", "新增合作记录", None


def preview(session: Session, kind: str, event_id: uuid.UUID, filename: str, data: bytes,
            actor: str = "system") -> ImportBatch:
    parsed = parse_file(filename, data)
    batch = ImportBatch(
        kind=kind,
        event_id=event_id,
        filename=filename,
        file_sha256=parsed.sha256,
        status="previewed",
        row_count=parsed.count,
        created_by=actor,
    )
    session.add(batch)
    session.flush()

    seen: dict[str, int] = {}
    for idx, raw in enumerate(parsed.rows, start=2):  # 第 1 行是表头
        row = validate_row(kind, raw, idx)
        key = (row.get("source_record_no") or "").strip()
        if key:
            if key in seen:
                action, message, target = "duplicate", f"与第 {seen[key]} 行来源记录号重复", None
            else:
                seen[key] = idx
                action, message, target = classify(session, kind, event_id, row)
        else:
            action, message, target = classify(session, kind, event_id, row)
        if action == "duplicate":
            batch.duplicate_count += 1
        elif action == "error":
            batch.error_count += 1
        elif action == "update":
            batch.update_count += 1
        else:
            batch.new_count += 1
        payload = {k: v for k, v in row.items() if k != "errors"}
        payload["errors"] = row["errors"]
        session.add(
            ImportRow(
                batch_id=batch.id,
                line_no=idx,
                action=action,
                status="needs_review" if action == "duplicate" else "pending",
                payload=payload,
                message=message,
                target_id=target,
                created_by=actor,
            )
        )
    session.flush()
    return batch


# ---------------------------------------------------------------- 落库
def _apply_roster_row(session: Session, event_id: uuid.UUID, payload: dict,
                      actor: str) -> uuid.UUID:
    record_no = payload.get("source_record_no")
    participation = _find_participation(session, event_id, record_no, payload.get("name"))
    if participation:
        person = session.get(Person, participation.person_id)
    else:
        person = None
        if record_no:
            person = session.scalar(
                select(Person).where(Person.source_record_no == record_no, Person.deleted_at.is_(None))
            )
        if person is None:
            person = Person(
                name=payload["name"],
                phone=payload.get("phone"),
                email=payload.get("email"),
                org_name=payload.get("org_name"),
                source_channel=payload.get("source_channel"),
                source_record_no=record_no,
                created_by=actor,
            )
            session.add(person)
            session.flush()
    if participation is None:
        participation = Participation(
            event_id=event_id,
            person_id=person.id,
            roles=payload.get("roles") or ["participant"],
            registration_status=payload.get("registration_status") or "pending",
            source_channel=payload.get("source_channel"),
            source_record_no=record_no,
            created_by=actor,
        )
        session.add(participation)
    else:
        participation.roles = sorted(set((participation.roles or []) + (payload.get("roles") or [])))
        participation.registration_status = payload.get("registration_status") or participation.registration_status
        participation.source_channel = payload.get("source_channel") or participation.source_channel
        participation.source_record_no = record_no or participation.source_record_no
    session.flush()
    return participation.id


def _apply_cooperation_row(session: Session, event_id: uuid.UUID, payload: dict,
                           actor: str) -> uuid.UUID:
    org = session.scalar(
        select(Org).where(Org.name == payload["org_name"], Org.deleted_at.is_(None))
    )
    if org is None:
        code = payload.get("org_code") or f"ORG-{uuid.uuid5(uuid.NAMESPACE_URL, payload['org_name']).hex[:8].upper()}"
        org = Org(code=code, name=payload["org_name"], created_by=actor)
        session.add(org)
        session.flush()
    coop = _find_cooperation(session, event_id, payload["org_name"], payload.get("source_record_no"))
    if coop is None:
        coop = Cooperation(
            event_id=event_id,
            org_id=org.id,
            stage=payload.get("stage") or "negotiating",
            owner=payload.get("owner"),
            negotiation_notes=payload.get("negotiation_notes"),
            source_channel=payload.get("source_channel"),
            source_record_no=payload.get("source_record_no"),
            created_by=actor,
        )
        session.add(coop)
    else:
        coop.stage = payload.get("stage") or coop.stage
        coop.owner = payload.get("owner") or coop.owner
        coop.negotiation_notes = payload.get("negotiation_notes") or coop.negotiation_notes
        coop.source_channel = payload.get("source_channel") or coop.source_channel
        coop.source_record_no = payload.get("source_record_no") or coop.source_record_no
    session.flush()

    if payload.get("benefit_code"):
        benefit = session.scalar(
            select(Benefit).where(Benefit.code == payload["benefit_code"], Benefit.deleted_at.is_(None))
        )
        if benefit is None:
            benefit = Benefit(
                code=payload["benefit_code"],
                event_id=event_id,
                cooperation_id=coop.id,
                provider_org_id=org.id,
                receiver_org_id=org.id,
                title=payload.get("benefit_title") or payload["benefit_code"],
                unit=payload.get("benefit_unit") or "份",
                quantity_planned=int(payload.get("benefit_quantity") or 0),
                created_by=actor,
            )
            session.add(benefit)
        else:
            benefit.quantity_planned = int(payload.get("benefit_quantity") or benefit.quantity_planned)
            benefit.unit = payload.get("benefit_unit") or benefit.unit
    return coop.id


def apply_batch(session: Session, batch: ImportBatch, actor: str = "system",
                only_rows: list[ImportRow] | None = None) -> dict:
    """确认导入：逐行落库，返回逐行回执与汇总。只处理待执行的行。"""
    rows = only_rows
    if rows is None:
        rows = list(
            session.scalars(
                select(ImportRow)
                .where(ImportRow.batch_id == batch.id, ImportRow.action.in_(("new", "update")))
                .order_by(ImportRow.line_no)
            )
        )
    summary = {"batch_id": str(batch.id), "success": 0, "failed": 0, "skipped": 0, "rows": []}
    if only_rows is None:
        # 回执要能解释「文件里 N 行，为什么只写入了 M 行」：疑似重复与错误行计入跳过。
        summary["skipped"] = int(session.scalar(
            select(func.count()).select_from(ImportRow).where(
                ImportRow.batch_id == batch.id,
                ImportRow.action.in_(("duplicate", "error")),
            )
        ) or 0)
    for row in rows:
        if row.action in ("duplicate", "error") and row.status != "pending":
            summary["skipped"] += 1
            continue
        try:
            payload = dict(row.payload or {})
            if payload.get("errors"):
                raise ValueError("；".join(payload["errors"]))
            # 单行用 SAVEPOINT，失败只回滚该行，其余行照常提交
            with session.begin_nested():
                if batch.kind == ROSTER:
                    if not payload.get("name"):
                        raise ValueError("缺少必填项：姓名")
                    target = _apply_roster_row(session, batch.event_id, payload, actor)
                else:
                    if not payload.get("org_name"):
                        raise ValueError("缺少必填项：机构名称")
                    target = _apply_cooperation_row(session, batch.event_id, payload, actor)
                row_row = session.get(ImportRow, row.id)
                row_row.status = "success"
                row_row.target_id = target
                row_row.message = row_row.message or "已写入"
            summary["success"] += 1
            summary["rows"].append(
                {"line_no": row.line_no, "status": "success", "message": "已写入", "target_id": str(target)}
            )
        except Exception as exc:  # 单行失败不影响其余行
            failed_row = session.get(ImportRow, row.id)
            failed_row.status = "failed"
            failed_row.message = str(exc)[:480]
            summary["failed"] += 1
            summary["rows"].append(
                {"line_no": row.line_no, "status": "failed", "message": failed_row.message}
            )
    batch.status = "applied" if summary["failed"] == 0 else "partially_failed"
    batch.new_count = sum(1 for r in session.scalars(
        select(ImportRow).where(ImportRow.batch_id == batch.id, ImportRow.action == "new",
                                ImportRow.status == "success")))
    batch.update_count = sum(1 for r in session.scalars(
        select(ImportRow).where(ImportRow.batch_id == batch.id, ImportRow.action == "update",
                                ImportRow.status == "success")))
    session.flush()
    return summary


def retry_failed(session: Session, batch: ImportBatch, corrections: list[dict],
                 actor: str = "system") -> dict:
    """只重试失败的行：corrections 为修正后的行（line_no + 字段），不重传整份文件。"""
    retryable = {
        r.line_no: r
        for r in session.scalars(
            select(ImportRow).where(
                ImportRow.batch_id == batch.id,
                ImportRow.status.in_(("failed", "pending")),
                ImportRow.action.in_(("error", "new", "update")),
            )
        )
    }
    if not retryable:
        return {"batch_id": str(batch.id), "success": 0, "failed": 0, "skipped": 0,
                "message": "该批次没有可重试的行", "rows": []}
    fixed: list[ImportRow] = []
    for item in corrections:
        line_no = int(item.get("line_no"))
        row = retryable.get(line_no)
        if row is None:
            continue
        payload = dict(row.payload or {})
        payload.update({k: v for k, v in item.items() if k != "line_no"})
        # 修正后重新校验（业务字段回灌为模板字段再走同一套规则）
        raw = _payload_to_raw(batch.kind, payload)
        check = validate_row(batch.kind, raw, line_no)
        if check["errors"]:
            row.message = "；".join(check["errors"])
            row.status = "failed"
            continue
        row.payload = {k: v for k, v in check.items() if k != "errors"}
        row.payload["errors"] = []
        row.action = "new"
        row.status = "pending"
        fixed.append(row)
    session.flush()
    return apply_batch(session, batch, actor=actor, only_rows=fixed)


def _payload_to_raw(kind: str, payload: dict) -> dict:
    """业务字段 → 模板表头，供重试时复用同一套校验规则。"""
    out: dict = {}
    for canon, alias in CANON_TO_ALIAS[kind].items():
        value = payload.get(canon)
        if isinstance(value, (list, tuple, set)):
            value = ",".join(str(v) for v in value)
        out[alias] = value
    return out


def log_audit(session: Session, actor: str, action: str, *, entity: str | None = None,
              entity_id: str | None = None, detail: dict | None = None,
              allowed: bool = True) -> None:
    session.add(
        AuditLog(
            actor=actor,
            action=action,
            entity=entity,
            entity_id=entity_id,
            detail=detail or {},
            allowed=allowed,
            created_at=datetime.now(timezone.utc),
        )
    )
