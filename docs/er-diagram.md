# EVT-10 ER 图

由 `python -m app.gen_docs` 从模型外键生成；`## 表` 小节列出全部表，Mermaid 图为实体关系。

```mermaid
erDiagram
    event ||--o{ area : "event_id"
    event ||--o{ session : "event_id"
    org ||--o{ cooperation : "org_id"
    event ||--o{ cooperation : "event_id"
    cooperation ||--o{ benefit : "cooperation_id"
    org ||--o{ benefit : "provider_org_id"
    benefit ||--o{ benefit_delivery : "benefit_id"
    annual_agreement ||--o{ agreement_allocation : "agreement_id"
    event ||--o{ agreement_allocation : "event_id"
    event ||--o{ participation : "event_id"
    person ||--o{ participation : "person_id"
    participation ||--o{ checkin : "participation_id"
    event ||--o{ task : "event_id"
    event ||--o{ shift : "event_id"
    event ||--o{ material : "event_id"
    event ||--o{ asset : "event_id"
    event ||--o{ post : "event_id"
    asset ||--o{ post : "asset_id"
    benefit ||--o{ post : "benefit_id"
    event ||--o{ project_entry : "event_id"
    project ||--o{ project_entry : "project_id"
    event ||--o{ round : "event_id"
    round ||--o{ score : "round_id"
    project ||--o{ score : "project_id"
    person ||--o{ score : "judge_person_id"
    event ||--o{ import_batch : "event_id"
    import_batch ||--o{ import_row : "batch_id"
    event ||--o{ export_record : "event_id"
```

## 表

- `audit_log`：审计日志。导入 / 导出 / 鉴权判定均留痕，`allowed` 标记是否放行。
- `org`：机构。跨活动复用，`code` 唯一。
- `person`：人员。同名允许存在（导入时不自动合并的依据）；`source_record_no` 保留来源记录号。
- `project`：参赛项目。
- `annual_agreement`：年度协议。机构年度框架，`code` 唯一。
- `event`：活动档案。日期待定的活动 `date_tbd=true` 且起止日期为空；日期齐备时由 CHECK 约束保证 end>=start。
- `area`：场区。同一活动内编号唯一（部分唯一索引，软删不占位）。
- `asset`：素材。`(event_id, name, version)` 唯一，一个素材可有多个版本。
- `cooperation`：合作。洽谈记录按活动隔离：`(event_id, org_id)` 唯一，同一机构在不同活动各有记录。
- `export_record`：导出记录。每次导出写一条，含筛选条件、脱敏标记与行数。
- `import_batch`：导入批次。记录文件指纹（sha256）、各类计数与状态。
- `material`：物料。记录提供方与数量（非负）。
- `participation`：参与记录。`(event_id, person_id)` 部分唯一索引：同一活动同一人员只有一条有效记录；身份存 JSON 数组。
- `project_entry`：参赛记录。`(event_id, project_id)` 部分唯一索引，项目通过它关联活动与赛道。
- `round`：评审轮次。`(event_id, track, seq)` 部分唯一索引。
- `task`：任务。归属单场活动。
- `benefit`：权益。`code` 全局唯一，关联提供方 / 接收方 / 单位，数量为整数。
- `checkin`：签到流水。`revoked_at` 非空表示已撤销并保留原因；`participation_id` 上是部分唯一索引，保证同时只有一条有效签到。
- `import_row`：导入行。保存预览分类、逐行结果与失败原因，失败行可单独重试。
- `score`：评分。`(round_id, project_id, judge_person_id)` 部分唯一索引且带 `is_valid` 条件：同一评委同一轮次同一项目只有一条有效评分；修改保留旧版本（`version` 递增、旧行 `is_valid=false`）。
- `session`：环节。`(event_id, code)` 唯一；跨日移场只更新 `held_date` 与 `area_id`，编号不变。
- `shift`：班次。归属单场活动，`ends_at > starts_at` 由 CHECK 约束保证。
- `agreement_allocation`：协议分配明细。`(agreement_id, event_id)` 唯一，把年度协议拆到多场活动。
- `benefit_delivery`：权益交付与验收。一个权益下挂多次交付，各自记录验收状态。
- `post`：宣发排期。`(event_id, topic, channel, account)` 唯一；一个选题可有多条渠道排期，可关联素材版本、发布回执与合作权益。

## 关键约束

| 约束 | 目标表 | 语义 |
| --- | --- | --- |
| `uq_participation_event_person` | participation | 同一活动＋人员只有一条有效参与记录 |
| `uq_checkin_active_participation` | checkin | 同一参与记录同时只有一条有效签到 |
| `uq_score_active` | score | 同一评委＋轮次＋项目只有一条有效评分 |
| `uq_session_event_code` | session | 环节编号在活动内唯一，跨日移场不改编号 |
| `uq_event_code` / `uq_org_code` / `uq_benefit_code` | event / org / benefit | 业务编号唯一（软删不占位） |
