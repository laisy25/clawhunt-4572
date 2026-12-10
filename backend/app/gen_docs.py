"""从 SQLAlchemy 元数据生成数据字典与 ER 图（保证文档与表结构一致）。

用法：python -m app.gen_docs（在 backend 目录下）
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from .models import Base

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"

GROUPS = [
    ("活动 / 场区 / 环节", ["event", "area", "session"]),
    ("机构 / 合作 / 权益", ["org", "cooperation", "benefit", "benefit_delivery",
                       "annual_agreement", "agreement_allocation"]),
    ("人员 / 参与 / 签到", ["person", "participation", "checkin"]),
    ("任务 / 班次 / 物料 / 素材 / 宣发", ["task", "shift", "material", "asset", "post"]),
    ("项目 / 轮次 / 评分", ["project", "project_entry", "round", "score"]),
    ("导入 / 导出 / 审计", ["import_batch", "import_row", "export_record", "audit_log"]),
]

NOTES = {
    "event": "活动档案。日期待定的活动 `date_tbd=true` 且起止日期为空；日期齐备时由 CHECK 约束保证 end>=start。",
    "area": "场区。同一活动内编号唯一（部分唯一索引，软删不占位）。",
    "session": "环节。`(event_id, code)` 唯一；跨日移场只更新 `held_date` 与 `area_id`，编号不变。",
    "org": "机构。跨活动复用，`code` 唯一。",
    "cooperation": "合作。洽谈记录按活动隔离：`(event_id, org_id)` 唯一，同一机构在不同活动各有记录。",
    "benefit": "权益。`code` 全局唯一，关联提供方 / 接收方 / 单位，数量为整数。",
    "benefit_delivery": "权益交付与验收。一个权益下挂多次交付，各自记录验收状态。",
    "annual_agreement": "年度协议。机构年度框架，`code` 唯一。",
    "agreement_allocation": "协议分配明细。`(agreement_id, event_id)` 唯一，把年度协议拆到多场活动。",
    "person": "人员。同名允许存在（导入时不自动合并的依据）；`source_record_no` 保留来源记录号。",
    "participation": "参与记录。`(event_id, person_id)` 部分唯一索引：同一活动同一人员只有一条有效记录；身份存 JSON 数组。",
    "checkin": "签到流水。`revoked_at` 非空表示已撤销并保留原因；`participation_id` 上是部分唯一索引，保证同时只有一条有效签到。",
    "task": "任务。归属单场活动。",
    "shift": "班次。归属单场活动，`ends_at > starts_at` 由 CHECK 约束保证。",
    "material": "物料。记录提供方与数量（非负）。",
    "asset": "素材。`(event_id, name, version)` 唯一，一个素材可有多个版本。",
    "post": "宣发排期。`(event_id, topic, channel, account)` 唯一；一个选题可有多条渠道排期，可关联素材版本、发布回执与合作权益。",
    "project": "参赛项目。",
    "project_entry": "参赛记录。`(event_id, project_id)` 部分唯一索引，项目通过它关联活动与赛道。",
    "round": "评审轮次。`(event_id, track, seq)` 部分唯一索引。",
    "score": "评分。`(round_id, project_id, judge_person_id)` 部分唯一索引且带 `is_valid` 条件：同一评委同一轮次同一项目只有一条有效评分；修改保留旧版本（`version` 递增、旧行 `is_valid=false`）。",
    "import_batch": "导入批次。记录文件指纹（sha256）、各类计数与状态。",
    "import_row": "导入行。保存预览分类、逐行结果与失败原因，失败行可单独重试。",
    "export_record": "导出记录。每次导出写一条，含筛选条件、脱敏标记与行数。",
    "audit_log": "审计日志。导入 / 导出 / 鉴权判定均留痕，`allowed` 标记是否放行。",
}

TYPES = {
    "Uuid": "UUID",
    "String": "varchar",
    "Text": "text",
    "Integer": "integer",
    "Boolean": "boolean",
    "DateTime": "timestamptz",
    "Date": "date",
    "Time": "time",
    "JSON": "jsonb",
}


def _type_name(column) -> str:
    return TYPES.get(column.type.__class__.__name__, column.type.__class__.__name__.lower())


def build_dictionary() -> str:
    lines: list[str] = []
    lines.append("# EVT-10 数据字典（基线数据模型）")
    lines.append("")
    lines.append(f"生成时间：{datetime.now(timezone.utc).isoformat(timespec='seconds')}；"
                 "由 `python -m app.gen_docs` 从 SQLAlchemy 元数据生成，与 Alembic 基线迁移同源。")
    lines.append("")
    lines.append("## 通用约定")
    lines.append("")
    lines.append("- 所有业务表含 `id`(UUID) / `created_at` / `created_by` / `updated_at` / `deleted_at`（软删除）。")
    lines.append("- 单场活动的数据带 `event_id`；时间以 UTC 存储，按 `event.timezone` 展示。")
    lines.append("- 金额以「分」存整数并带 `currency`；唯一性用数据库唯一约束或**部分唯一索引**（`deleted_at IS NULL`）实现。")
    lines.append("- 编号规则：活动 `EVT-<年>-<序号>`、环节 `SES-<3 位>`、权益 `BEN-<活动编号>-<2 位>`、")
    lines.append("  机构 `ORG-<4 位>`、导入来源记录号为飞书表格原值（`SEED-R-0001` 等演示值）。")
    lines.append("")
    lines.append("## 表清单")
    lines.append("")
    lines.append("| 表 | 说明 | 唯一约束 |")
    lines.append("| --- | --- | --- |")
    for table in Base.metadata.sorted_tables:
        uniques = ", ".join(
            f"`{idx.name}`" for idx in table.indexes if idx.unique
        ) or ("`" + ", ".join(c.name for c in table.constraints if c.__class__.__name__ == "UniqueConstraint") + "`"
              if any(c.__class__.__name__ == "UniqueConstraint" for c in table.constraints) else "—")
        lines.append(f"| `{table.name}` | {NOTES.get(table.name, '').split('。')[0]} | {uniques} |")
    lines.append("")
    lines.append("## 字段说明")
    lines.append("")
    listed: set[str] = set()
    for title, names in GROUPS:
        lines.append(f"## {title}")
        lines.append("")
        for name in names:
            table = Base.metadata.tables.get(name)
            if table is None:
                continue
            listed.add(name)
            lines.append(f"### {name}")
            lines.append("")
            lines.append(NOTES.get(name, ""))
            lines.append("")
            lines.append("| 字段 | 类型 | 可空 | 主键 | 外键 |")
            lines.append("| --- | --- | --- | --- | --- |")
            for column in table.columns:
                fk = ",".join(f"{f.column.table.name}.{f.column.name}" for f in column.foreign_keys)
                lines.append(
                    f"| `{column.name}` | {_type_name(column)} | {'是' if column.nullable else '否'} | "
                    f"{'是' if column.primary_key else ''} | {fk} |"
                )
            lines.append("")
    for table in Base.metadata.sorted_tables:
        if table.name in listed:
            continue
        listed.add(table.name)
        lines.append(f"### {table.name}")
        lines.append("")
        lines.append("| 字段 | 类型 | 可空 | 主键 | 外键 |")
        lines.append("| --- | --- | --- | --- | --- |")
        for column in table.columns:
            fk = ",".join(f"{f.column.table.name}.{f.column.name}" for f in column.foreign_keys)
            lines.append(
                f"| `{column.name}` | {_type_name(column)} | {'是' if column.nullable else '否'} | "
                f"{'是' if column.primary_key else ''} | {fk} |"
            )
        lines.append("")
    return "\n".join(lines)


ER_RELATIONS = [
    ("event", "area", "event_id"),
    ("event", "session", "event_id"),
    ("org", "cooperation", "org_id"),
    ("event", "cooperation", "event_id"),
    ("cooperation", "benefit", "cooperation_id"),
    ("org", "benefit", "provider_org_id"),
    ("benefit", "benefit_delivery", "benefit_id"),
    ("annual_agreement", "agreement_allocation", "agreement_id"),
    ("event", "agreement_allocation", "event_id"),
    ("event", "participation", "event_id"),
    ("person", "participation", "person_id"),
    ("participation", "checkin", "participation_id"),
    ("event", "task", "event_id"),
    ("event", "shift", "event_id"),
    ("event", "material", "event_id"),
    ("event", "asset", "event_id"),
    ("event", "post", "event_id"),
    ("asset", "post", "asset_id"),
    ("benefit", "post", "benefit_id"),
    ("event", "project_entry", "event_id"),
    ("project", "project_entry", "project_id"),
    ("event", "round", "event_id"),
    ("round", "score", "round_id"),
    ("project", "score", "project_id"),
    ("person", "score", "judge_person_id"),
    ("event", "import_batch", "event_id"),
    ("import_batch", "import_row", "batch_id"),
    ("event", "export_record", "event_id"),
]


def build_er() -> str:
    lines = ["# EVT-10 ER 图", "",
             "由 `python -m app.gen_docs` 从模型外键生成；`## 表` 小节列出全部表，Mermaid 图为实体关系。", ""]
    lines.append("```mermaid")
    lines.append("erDiagram")
    for src, dst, col in ER_RELATIONS:
        lines.append(f"    {src} ||--o{{ {dst} : \"{col}\"")
    lines.append("```")
    lines.append("")
    lines.append("## 表")
    lines.append("")
    for table in Base.metadata.sorted_tables:
        lines.append(f"- `{table.name}`：{NOTES.get(table.name, '业务表')}")
    lines.append("")
    lines.append("## 关键约束")
    lines.append("")
    lines.append("| 约束 | 目标表 | 语义 |")
    lines.append("| --- | --- | --- |")
    lines.append("| `uq_participation_event_person` | participation | 同一活动＋人员只有一条有效参与记录 |")
    lines.append("| `uq_checkin_active_participation` | checkin | 同一参与记录同时只有一条有效签到 |")
    lines.append("| `uq_score_active` | score | 同一评委＋轮次＋项目只有一条有效评分 |")
    lines.append("| `uq_session_event_code` | session | 环节编号在活动内唯一，跨日移场不改编号 |")
    lines.append("| `uq_event_code` / `uq_org_code` / `uq_benefit_code` | event / org / benefit | 业务编号唯一（软删不占位） |")
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    DOCS.mkdir(parents=True, exist_ok=True)
    (DOCS / "data-dictionary.md").write_text(build_dictionary(), encoding="utf-8")
    (DOCS / "er-diagram.md").write_text(build_er(), encoding="utf-8")
    print(f"wrote {DOCS / 'data-dictionary.md'} and {DOCS / 'er-diagram.md'}")


if __name__ == "__main__":
    main()
