"""名单导出（AC5）：导前权限、脱敏、导出记录与审计日志（EVT-09 桩）。"""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app import importer
from app.exporter import AuthzStub, ExportDenied, export_roster
from app.models import AuditLog, ExportRecord, Participation, Person
from conftest import roster_csv

ROWS = [
    {"来源记录号": "R-0101", "姓名": "导出甲", "手机": "13800000001", "邮箱": "a@example.test",
     "身份": "参与者", "报名状态": "已确认", "来源渠道": "feishu"},
    {"来源记录号": "R-0102", "姓名": "导出乙", "手机": "13800000002", "邮箱": "b@example.test",
     "身份": "志愿者", "报名状态": "待确认", "来源渠道": "feishu"},
]


@pytest.fixture()
def seeded(session, event):
    batch = importer.preview(session, importer.ROSTER, event.id, "roster.csv", roster_csv(ROWS))
    importer.apply_batch(session, batch)
    session.commit()
    return event


def test_export_denied_without_permission_and_audited(session, seeded):
    with pytest.raises(ExportDenied):
        export_roster(session, event_id=seeded.id, actor="张三", roles={"viewer"},
                      authz=AuthzStub(contact_fields={"phone"}))
    audits = list(session.scalars(select(AuditLog).where(AuditLog.action == "roster.export")))
    assert audits and audits[-1].allowed is False
    assert session.scalar(select(ExportRecord)) is None


def test_export_masks_contacts_without_field_grant(session, seeded):
    payload, meta = export_roster(session, event_id=seeded.id, actor="运营甲",
                                  roles={"ops_editor"}, authz=AuthzStub(contact_fields=set()))
    text = payload.decode("utf-8-sig")
    assert meta["masked"] is True
    assert "13800000001" not in text
    assert "138****0001" in text
    assert "a@example.test" not in text
    assert "@example.test" in text

    records = list(session.scalars(select(ExportRecord)))
    assert len(records) == 1 and records[0].masked is True
    actions = [a.action for a in session.scalars(select(AuditLog))]
    assert "roster.export" in actions and "roster.export.succeeded" in actions


def test_export_full_contacts_when_authorized(session, seeded):
    payload, meta = export_roster(session, event_id=seeded.id, actor="运营乙",
                                  roles={"ops_editor"},
                                  authz=AuthzStub(contact_fields={"phone", "email"}))
    text = payload.decode("utf-8-sig")
    assert meta["masked"] is False
    assert "13800000001" in text and "a@example.test" in text


def test_export_filters_by_status_and_role(session, seeded):
    payload, meta = export_roster(session, event_id=seeded.id, actor="运营丙",
                                  roles={"ops_editor"}, status="pending")
    text = payload.decode("utf-8-sig")
    assert meta["rows"] == 1 and "导出乙" in text and "导出甲" not in text

    payload2, meta2 = export_roster(session, event_id=seeded.id, actor="运营丙",
                                    roles={"ops_editor"}, role="volunteer")
    assert meta2["rows"] == 1

    payload3, _ = export_roster(session, event_id=seeded.id, actor="运营丙",
                                roles={"ops_editor"}, fmt="xlsx")
    assert payload3[:2] == b"PK"


def test_export_denied_writes_no_rows(session, seeded):
    before = len(list(session.scalars(select(Participation))))
    with pytest.raises(ExportDenied):
        export_roster(session, event_id=seeded.id, actor="访客", roles=set())
    assert len(list(session.scalars(select(Participation)))) == before
