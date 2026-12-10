"""导入管线（AC1–AC5）：预览分类、幂等、同名不合并、逐行错误与单行重试、来源字段保留。"""
from __future__ import annotations

from sqlalchemy import func, select

from app import importer
from app.models import Benefit, Cooperation, ImportRow, Participation, Person
from conftest import roster_csv, roster_xlsx

COOP_HEADER = ["来源记录号", "机构名称", "合作阶段", "权益编号", "权益名称", "权益单位", "权益数量", "来源渠道"]


def coop_csv(rows: list[dict]) -> bytes:
    return roster_csv(rows, header=COOP_HEADER)


ROWS = [
    {"来源记录号": "R-0001", "姓名": "演示一", "手机": "13900000001", "身份": "参与者", "报名状态": "已确认", "来源渠道": "feishu"},
    {"来源记录号": "R-0002", "姓名": "演示二", "手机": "13900000002", "身份": "志愿者,评委", "报名状态": "待确认", "来源渠道": "feishu"},
    {"来源记录号": "R-0003", "姓名": "演示三", "手机": "13900000003", "身份": "嘉宾", "报名状态": "已确认", "来源渠道": "manual"},
]


def _preview(session, event, rows, filename="roster.csv", data=None):
    return importer.preview(session, importer.ROSTER, event.id, filename, data or roster_csv(rows))


def test_preview_classifies_new_rows(session, event):
    batch = _preview(session, event, ROWS)
    session.commit()
    assert batch.row_count == 3
    assert batch.new_count == 3
    assert batch.duplicate_count == 0
    assert batch.error_count == 0


def test_same_file_twice_second_import_has_zero_new(session, event):
    """AC1：同一份文件导入两次，第二次的**预览**与**确认导入结果**的新增数都为 0。"""
    data = roster_csv(ROWS)
    first = _preview(session, event, ROWS, data=data)
    first_result = importer.apply_batch(session, first)
    session.commit()
    assert first.new_count == 3
    assert first_result["success"] == 3

    second = _preview(session, event, ROWS, data=data)
    # 预览阶段：新增 0、全部走更新
    assert second.new_count == 0
    assert second.update_count == 3
    assert second.duplicate_count == 0
    second_result = importer.apply_batch(session, second)
    session.commit()
    # 确认导入后：新增仍为 0，参与记录数不变
    assert second.new_count == 0
    assert second_result["success"] == 3
    assert session.scalar(select(func.count()).select_from(Participation)) == 3
    rows = list(session.scalars(select(Participation).where(Participation.deleted_at.is_(None))))
    assert len(rows) == 3
    # 两个批次的新增计数都落在批次头，可回溯
    assert first.new_count == 3 and second.new_count == 0


def test_same_name_without_record_no_is_flagged_not_merged(session, event):
    """AC2：同名但无来源记录号 → 标为疑似重复并转人工核对，不自动合并。"""
    batch = _preview(session, event, ROWS[:1])
    importer.apply_batch(session, batch)
    session.commit()

    same_name = [{"姓名": "演示一", "手机": "13900000009", "身份": "参与者", "报名状态": "已确认", "来源渠道": "manual"}]
    batch2 = _preview(session, event, same_name)
    session.commit()
    assert batch2.new_count == 0
    assert batch2.duplicate_count == 1
    row = session.scalar(select(ImportRow).where(ImportRow.batch_id == batch2.id))
    assert row.action == "duplicate"
    assert row.status == "needs_review"  # 转入人工核对队列（EVT-05 的核对界面）
    assert "同名" in row.message
    assert session.scalar(select(Participation).where(Participation.source_record_no == "R-0001")).id

    result = importer.apply_batch(session, batch2)
    session.commit()
    assert result["success"] == 0
    persons = list(session.scalars(select(Person).where(Person.name == "演示一",
                                                       Person.deleted_at.is_(None))))
    assert len(persons) == 1  # 未新建第二个人，不自动合并
    assert batch2.duplicate_count == 1


def test_error_rows_reported_and_retried_individually(session, event):
    """AC3：错误行逐行给原因，其余行照常导入；修正后只重试失败行。"""
    rows = [
        ROWS[0],
        {"来源记录号": "R-0009", "姓名": "", "身份": "参与者", "报名状态": "已确认"},  # 缺姓名
        {"来源记录号": "R-0010", "姓名": "演示十", "身份": "参与者", "报名状态": "已录取"},  # 状态非法
        ROWS[1],
    ]
    batch = _preview(session, event, rows)
    result = importer.apply_batch(session, batch)
    session.commit()
    assert result["success"] == 2
    assert result["failed"] == 0
    assert result["skipped"] == 2  # 两行错误计入跳过，回执能解释 4 行为何只写入 2 行
    assert batch.error_count == 2
    errors = list(session.scalars(select(ImportRow).where(ImportRow.batch_id == batch.id,
                                                          ImportRow.action == "error")))
    messages = {r.line_no: r.message for r in errors}
    assert "缺少必填项：姓名" in messages[3]
    assert "报名状态值非法" in messages[4]
    assert len(list(session.scalars(select(Participation)))) == 2

    # 只提交修正后的两行，不重传整份文件
    fixed = importer.retry_failed(session, batch, [
        {"line_no": 3, "name": "演示九", "source_record_no": "R-0009", "roles": ["participant"],
         "registration_status": "confirmed"},
        {"line_no": 4, "registration_status": "confirmed"},
    ])
    session.commit()
    assert fixed["success"] == 2, fixed
    assert len(list(session.scalars(select(Participation)))) == 4
    assert batch.status == "applied"


def test_retry_without_correction_keeps_row_failed(session, event):
    rows = [ROWS[0], {"来源记录号": "R-0011", "姓名": "", "报名状态": "已确认"}]
    batch = _preview(session, event, rows)
    importer.apply_batch(session, batch)
    session.commit()
    out = importer.retry_failed(session, batch, [{"line_no": 3}])
    session.commit()
    assert out["success"] == 0
    failed = session.scalar(select(ImportRow).where(ImportRow.batch_id == batch.id,
                                                    ImportRow.line_no == 3))
    assert failed.status == "failed"


def test_update_by_record_no_keeps_source_fields(session, event):
    """AC4：有来源记录号的行再次导入是更新而不是新增，来源记录号与渠道保留。"""
    batch = _preview(session, event, ROWS[:1])
    importer.apply_batch(session, batch)
    session.commit()
    update_rows = [{"来源记录号": "R-0001", "姓名": "演示一", "手机": "13900000001",
                    "身份": "参与者,嘉宾", "报名状态": "confirmed", "来源渠道": "partner"}]
    batch2 = _preview(session, event, update_rows)
    importer.apply_batch(session, batch2)
    session.commit()
    participations = list(session.scalars(select(Participation).where(Participation.deleted_at.is_(None))))
    assert len(participations) == 1
    p = participations[0]
    assert p.source_record_no == "R-0001"
    assert p.source_channel == "partner"
    assert set(p.roles) == {"participant", "guest"}
    assert batch2.update_count == 1
    assert batch2.new_count == 0


def test_xlsx_and_csv_produce_same_preview(session, event):
    csv_batch = _preview(session, event, ROWS)
    xlsx_batch = _preview(session, event, ROWS, filename="roster.xlsx", data=roster_xlsx(ROWS))
    session.commit()
    assert csv_batch.new_count == xlsx_batch.new_count == 3
    assert xlsx_batch.row_count == 3


def test_in_file_duplicate_record_no_is_flagged(session, event):
    rows = [ROWS[0], dict(ROWS[0], 姓名="演示一改")]
    batch = _preview(session, event, rows)
    session.commit()
    assert batch.duplicate_count == 1
    assert batch.new_count == 1


def test_cooperation_import_creates_and_then_updates(session, event):
    rows = [{"来源记录号": "C-0001", "机构名称": "演示机构甲", "合作阶段": "已签约",
             "权益编号": "BEN-DEMO-01", "权益名称": "现场展位", "权益单位": "个",
             "权益数量": "2", "来源渠道": "partner"}]
    batch = importer.preview(session, importer.COOPERATION, event.id, "coop.csv", coop_csv(rows))
    result = importer.apply_batch(session, batch)
    session.commit()
    assert result["success"] == 1
    coop = session.scalar(select(Cooperation).where(Cooperation.deleted_at.is_(None)))
    benefit = session.scalar(select(Benefit).where(Benefit.deleted_at.is_(None)))
    assert coop.stage == "signed"
    assert benefit.quantity_planned == 2
    assert benefit.code == "BEN-DEMO-01"

    rows2 = [dict(rows[0], 权益数量="5", 合作阶段="confirmed")]
    batch2 = importer.preview(session, importer.COOPERATION, event.id, "coop.csv", coop_csv(rows2))
    importer.apply_batch(session, batch2)
    session.commit()
    assert len(list(session.scalars(select(Cooperation)))) == 1
    assert len(list(session.scalars(select(Benefit)))) == 1
    assert session.scalar(select(Benefit)).quantity_planned == 5
    assert batch2.update_count == 1
    assert batch2.new_count == 0


def test_cooperation_invalid_stage_is_row_error(session, event):
    rows = [{"来源记录号": "C-0002", "机构名称": "演示机构乙", "合作阶段": "很心动",
             "权益编号": "BEN-DEMO-02", "权益名称": "曝光", "权益数量": "1"}]
    batch = importer.preview(session, importer.COOPERATION, event.id, "coop.csv", coop_csv(rows))
    session.commit()
    assert batch.error_count == 1
    assert "合作阶段值非法" in session.scalar(select(ImportRow).where(ImportRow.batch_id == batch.id)).message


def test_preview_rejects_unparseable_file(session, event):
    import pytest

    with pytest.raises(importer.ImportParseError):
        importer.preview(session, importer.ROSTER, event.id, "empty.csv", b"")


def test_shipped_templates_parse_and_validate(session, event):
    """交付物里的两类导入模板（csv，表头同飞书导出）能被管线直接解析、无校验错误。"""
    from pathlib import Path

    templates = Path(__file__).resolve().parents[1] / "templates"
    roster = importer.parse_file("roster_template.csv", (templates / "roster_template.csv").read_bytes())
    coop = importer.parse_file("cooperation_template.csv",
                               (templates / "cooperation_template.csv").read_bytes())
    assert roster.format == "csv" and roster.count == 3
    assert coop.count == 2

    for line_no, raw in enumerate(roster.rows, start=2):
        row = importer.validate_row(importer.ROSTER, raw, line_no)
        assert row["errors"] == [], (line_no, row["errors"])
        assert row["source_record_no"] and row["name"] and row["roles"]
    for line_no, raw in enumerate(coop.rows, start=2):
        row = importer.validate_row(importer.COOPERATION, raw, line_no)
        assert row["errors"] == [], (line_no, row["errors"])
        assert row["stage"] in importer.STAGES
        assert row["benefit_code"] and row["benefit_quantity"] >= 0
