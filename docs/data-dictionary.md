# EVT-10 数据字典（基线数据模型）

生成时间：2026-12-09T16:32:02+00:00；由 `python -m app.gen_docs` 从 SQLAlchemy 元数据生成，与 Alembic 基线迁移同源。

## 通用约定

- 所有业务表含 `id`(UUID) / `created_at` / `created_by` / `updated_at` / `deleted_at`（软删除）。
- 单场活动的数据带 `event_id`；时间以 UTC 存储，按 `event.timezone` 展示。
- 金额以「分」存整数并带 `currency`；唯一性用数据库唯一约束或**部分唯一索引**（`deleted_at IS NULL`）实现。
- 编号规则：活动 `EVT-<年>-<序号>`、环节 `SES-<3 位>`、权益 `BEN-<活动编号>-<2 位>`、
  机构 `ORG-<4 位>`、导入来源记录号为飞书表格原值（`SEED-R-0001` 等演示值）。

## 表清单

| 表 | 说明 | 唯一约束 |
| --- | --- | --- |
| `audit_log` | 审计日志 | — |
| `org` | 机构 | `uq_org_code` |
| `person` | 人员 | — |
| `project` | 参赛项目 | — |
| `annual_agreement` | 年度协议 | `uq_agreement_code` |
| `event` | 活动档案 | `uq_event_code` |
| `area` | 场区 | `uq_area_event_code` |
| `asset` | 素材 | `uq_asset_version` |
| `cooperation` | 合作 | `uq_cooperation_event_org` |
| `export_record` | 导出记录 | — |
| `import_batch` | 导入批次 | — |
| `material` | 物料 | — |
| `participation` | 参与记录 | `uq_participation_event_person` |
| `project_entry` | 参赛记录 | `uq_project_entry` |
| `round` | 评审轮次 | `uq_round_event_track_seq` |
| `task` | 任务 | — |
| `benefit` | 权益 | `uq_benefit_code` |
| `checkin` | 签到流水 | `uq_checkin_active_participation` |
| `import_row` | 导入行 | `uq_import_row_line` |
| `score` | 评分 | `uq_score_active` |
| `session` | 环节 | `uq_session_event_code` |
| `shift` | 班次 | — |
| `agreement_allocation` | 协议分配明细 | `uq_allocation_agreement_event` |
| `benefit_delivery` | 权益交付与验收 | — |
| `post` | 宣发排期 | `uq_post_slot` |

## 字段说明

## 活动 / 场区 / 环节

### event

活动档案。日期待定的活动 `date_tbd=true` 且起止日期为空；日期齐备时由 CHECK 约束保证 end>=start。

| 字段 | 类型 | 可空 | 主键 | 外键 |
| --- | --- | --- | --- | --- |
| `code` | varchar | 否 |  |  |
| `name` | varchar | 否 |  |  |
| `host_org_id` | UUID | 是 |  | org.id |
| `cohosted` | boolean | 否 |  |  |
| `start_date` | date | 是 |  |  |
| `end_date` | date | 是 |  |  |
| `date_tbd` | boolean | 否 |  |  |
| `timezone` | varchar | 否 |  |  |
| `status` | varchar | 否 |  |  |
| `published_version` | integer | 否 |  |  |
| `id` | UUID | 否 | 是 |  |
| `created_at` | timestamptz | 否 |  |  |
| `created_by` | varchar | 是 |  |  |
| `updated_at` | timestamptz | 否 |  |  |
| `deleted_at` | timestamptz | 是 |  |  |

### area

场区。同一活动内编号唯一（部分唯一索引，软删不占位）。

| 字段 | 类型 | 可空 | 主键 | 外键 |
| --- | --- | --- | --- | --- |
| `event_id` | UUID | 否 |  | event.id |
| `code` | varchar | 否 |  |  |
| `name` | varchar | 否 |  |  |
| `capacity` | integer | 是 |  |  |
| `id` | UUID | 否 | 是 |  |
| `created_at` | timestamptz | 否 |  |  |
| `created_by` | varchar | 是 |  |  |
| `updated_at` | timestamptz | 否 |  |  |
| `deleted_at` | timestamptz | 是 |  |  |

### session

环节。`(event_id, code)` 唯一；跨日移场只更新 `held_date` 与 `area_id`，编号不变。

| 字段 | 类型 | 可空 | 主键 | 外键 |
| --- | --- | --- | --- | --- |
| `event_id` | UUID | 否 |  | event.id |
| `code` | varchar | 否 |  |  |
| `title` | varchar | 否 |  |  |
| `held_date` | date | 否 |  |  |
| `start_time` | time | 否 |  |  |
| `end_time` | time | 否 |  |  |
| `area_id` | UUID | 是 |  | area.id |
| `guest_name` | varchar | 是 |  |  |
| `status` | varchar | 否 |  |  |
| `id` | UUID | 否 | 是 |  |
| `created_at` | timestamptz | 否 |  |  |
| `created_by` | varchar | 是 |  |  |
| `updated_at` | timestamptz | 否 |  |  |
| `deleted_at` | timestamptz | 是 |  |  |

## 机构 / 合作 / 权益

### org

机构。跨活动复用，`code` 唯一。

| 字段 | 类型 | 可空 | 主键 | 外键 |
| --- | --- | --- | --- | --- |
| `code` | varchar | 否 |  |  |
| `name` | varchar | 否 |  |  |
| `kind` | varchar | 否 |  |  |
| `contact_name` | varchar | 是 |  |  |
| `contact_phone` | varchar | 是 |  |  |
| `contact_email` | varchar | 是 |  |  |
| `id` | UUID | 否 | 是 |  |
| `created_at` | timestamptz | 否 |  |  |
| `created_by` | varchar | 是 |  |  |
| `updated_at` | timestamptz | 否 |  |  |
| `deleted_at` | timestamptz | 是 |  |  |

### cooperation

合作。洽谈记录按活动隔离：`(event_id, org_id)` 唯一，同一机构在不同活动各有记录。

| 字段 | 类型 | 可空 | 主键 | 外键 |
| --- | --- | --- | --- | --- |
| `event_id` | UUID | 否 |  | event.id |
| `org_id` | UUID | 否 |  | org.id |
| `stage` | varchar | 否 |  |  |
| `owner` | varchar | 是 |  |  |
| `negotiation_notes` | text | 是 |  |  |
| `source_channel` | varchar | 是 |  |  |
| `source_record_no` | varchar | 是 |  |  |
| `id` | UUID | 否 | 是 |  |
| `created_at` | timestamptz | 否 |  |  |
| `created_by` | varchar | 是 |  |  |
| `updated_at` | timestamptz | 否 |  |  |
| `deleted_at` | timestamptz | 是 |  |  |

### benefit

权益。`code` 全局唯一，关联提供方 / 接收方 / 单位，数量为整数。

| 字段 | 类型 | 可空 | 主键 | 外键 |
| --- | --- | --- | --- | --- |
| `code` | varchar | 否 |  |  |
| `event_id` | UUID | 否 |  | event.id |
| `cooperation_id` | UUID | 是 |  | cooperation.id |
| `provider_org_id` | UUID | 否 |  | org.id |
| `receiver_org_id` | UUID | 否 |  | org.id |
| `title` | varchar | 否 |  |  |
| `unit` | varchar | 否 |  |  |
| `quantity_planned` | integer | 否 |  |  |
| `amount_cents` | integer | 是 |  |  |
| `currency` | varchar | 否 |  |  |
| `status` | varchar | 否 |  |  |
| `id` | UUID | 否 | 是 |  |
| `created_at` | timestamptz | 否 |  |  |
| `created_by` | varchar | 是 |  |  |
| `updated_at` | timestamptz | 否 |  |  |
| `deleted_at` | timestamptz | 是 |  |  |

### benefit_delivery

权益交付与验收。一个权益下挂多次交付，各自记录验收状态。

| 字段 | 类型 | 可空 | 主键 | 外键 |
| --- | --- | --- | --- | --- |
| `benefit_id` | UUID | 否 |  | benefit.id |
| `delivered_at` | timestamptz | 是 |  |  |
| `quantity` | integer | 否 |  |  |
| `acceptance_status` | varchar | 否 |  |  |
| `accepted_at` | timestamptz | 是 |  |  |
| `note` | text | 是 |  |  |
| `id` | UUID | 否 | 是 |  |
| `created_at` | timestamptz | 否 |  |  |
| `created_by` | varchar | 是 |  |  |
| `updated_at` | timestamptz | 否 |  |  |
| `deleted_at` | timestamptz | 是 |  |  |

### annual_agreement

年度协议。机构年度框架，`code` 唯一。

| 字段 | 类型 | 可空 | 主键 | 外键 |
| --- | --- | --- | --- | --- |
| `code` | varchar | 否 |  |  |
| `org_id` | UUID | 否 |  | org.id |
| `year` | integer | 否 |  |  |
| `amount_cents` | integer | 是 |  |  |
| `currency` | varchar | 否 |  |  |
| `id` | UUID | 否 | 是 |  |
| `created_at` | timestamptz | 否 |  |  |
| `created_by` | varchar | 是 |  |  |
| `updated_at` | timestamptz | 否 |  |  |
| `deleted_at` | timestamptz | 是 |  |  |

### agreement_allocation

协议分配明细。`(agreement_id, event_id)` 唯一，把年度协议拆到多场活动。

| 字段 | 类型 | 可空 | 主键 | 外键 |
| --- | --- | --- | --- | --- |
| `agreement_id` | UUID | 否 |  | annual_agreement.id |
| `event_id` | UUID | 否 |  | event.id |
| `benefit_id` | UUID | 是 |  | benefit.id |
| `amount_cents` | integer | 是 |  |  |
| `note` | text | 是 |  |  |
| `id` | UUID | 否 | 是 |  |
| `created_at` | timestamptz | 否 |  |  |
| `created_by` | varchar | 是 |  |  |
| `updated_at` | timestamptz | 否 |  |  |
| `deleted_at` | timestamptz | 是 |  |  |

## 人员 / 参与 / 签到

### person

人员。同名允许存在（导入时不自动合并的依据）；`source_record_no` 保留来源记录号。

| 字段 | 类型 | 可空 | 主键 | 外键 |
| --- | --- | --- | --- | --- |
| `name` | varchar | 否 |  |  |
| `phone` | varchar | 是 |  |  |
| `email` | varchar | 是 |  |  |
| `org_name` | varchar | 是 |  |  |
| `source_channel` | varchar | 是 |  |  |
| `source_record_no` | varchar | 是 |  |  |
| `id` | UUID | 否 | 是 |  |
| `created_at` | timestamptz | 否 |  |  |
| `created_by` | varchar | 是 |  |  |
| `updated_at` | timestamptz | 否 |  |  |
| `deleted_at` | timestamptz | 是 |  |  |

### participation

参与记录。`(event_id, person_id)` 部分唯一索引：同一活动同一人员只有一条有效记录；身份存 JSON 数组。

| 字段 | 类型 | 可空 | 主键 | 外键 |
| --- | --- | --- | --- | --- |
| `event_id` | UUID | 否 |  | event.id |
| `person_id` | UUID | 否 |  | person.id |
| `roles` | jsonb | 否 |  |  |
| `registration_status` | varchar | 否 |  |  |
| `source_channel` | varchar | 是 |  |  |
| `source_record_no` | varchar | 是 |  |  |
| `id` | UUID | 否 | 是 |  |
| `created_at` | timestamptz | 否 |  |  |
| `created_by` | varchar | 是 |  |  |
| `updated_at` | timestamptz | 否 |  |  |
| `deleted_at` | timestamptz | 是 |  |  |

### checkin

签到流水。`revoked_at` 非空表示已撤销并保留原因；`participation_id` 上是部分唯一索引，保证同时只有一条有效签到。

| 字段 | 类型 | 可空 | 主键 | 外键 |
| --- | --- | --- | --- | --- |
| `event_id` | UUID | 否 |  | event.id |
| `participation_id` | UUID | 否 |  | participation.id |
| `checked_in_at` | timestamptz | 否 |  |  |
| `method` | varchar | 否 |  |  |
| `revoked_at` | timestamptz | 是 |  |  |
| `revoke_reason` | varchar | 是 |  |  |
| `id` | UUID | 否 | 是 |  |
| `created_at` | timestamptz | 否 |  |  |
| `created_by` | varchar | 是 |  |  |
| `updated_at` | timestamptz | 否 |  |  |
| `deleted_at` | timestamptz | 是 |  |  |

## 任务 / 班次 / 物料 / 素材 / 宣发

### task

任务。归属单场活动。

| 字段 | 类型 | 可空 | 主键 | 外键 |
| --- | --- | --- | --- | --- |
| `event_id` | UUID | 否 |  | event.id |
| `title` | varchar | 否 |  |  |
| `status` | varchar | 否 |  |  |
| `owner` | varchar | 是 |  |  |
| `due_date` | date | 是 |  |  |
| `id` | UUID | 否 | 是 |  |
| `created_at` | timestamptz | 否 |  |  |
| `created_by` | varchar | 是 |  |  |
| `updated_at` | timestamptz | 否 |  |  |
| `deleted_at` | timestamptz | 是 |  |  |

### shift

班次。归属单场活动，`ends_at > starts_at` 由 CHECK 约束保证。

| 字段 | 类型 | 可空 | 主键 | 外键 |
| --- | --- | --- | --- | --- |
| `event_id` | UUID | 否 |  | event.id |
| `title` | varchar | 否 |  |  |
| `area_id` | UUID | 是 |  | area.id |
| `starts_at` | timestamptz | 否 |  |  |
| `ends_at` | timestamptz | 否 |  |  |
| `headcount` | integer | 否 |  |  |
| `id` | UUID | 否 | 是 |  |
| `created_at` | timestamptz | 否 |  |  |
| `created_by` | varchar | 是 |  |  |
| `updated_at` | timestamptz | 否 |  |  |
| `deleted_at` | timestamptz | 是 |  |  |

### material

物料。记录提供方与数量（非负）。

| 字段 | 类型 | 可空 | 主键 | 外键 |
| --- | --- | --- | --- | --- |
| `event_id` | UUID | 否 |  | event.id |
| `name` | varchar | 否 |  |  |
| `provider_org_id` | UUID | 是 |  | org.id |
| `quantity` | integer | 否 |  |  |
| `unit` | varchar | 否 |  |  |
| `id` | UUID | 否 | 是 |  |
| `created_at` | timestamptz | 否 |  |  |
| `created_by` | varchar | 是 |  |  |
| `updated_at` | timestamptz | 否 |  |  |
| `deleted_at` | timestamptz | 是 |  |  |

### asset

素材。`(event_id, name, version)` 唯一，一个素材可有多个版本。

| 字段 | 类型 | 可空 | 主键 | 外键 |
| --- | --- | --- | --- | --- |
| `event_id` | UUID | 否 |  | event.id |
| `name` | varchar | 否 |  |  |
| `version` | integer | 否 |  |  |
| `url` | varchar | 是 |  |  |
| `kind` | varchar | 否 |  |  |
| `id` | UUID | 否 | 是 |  |
| `created_at` | timestamptz | 否 |  |  |
| `created_by` | varchar | 是 |  |  |
| `updated_at` | timestamptz | 否 |  |  |
| `deleted_at` | timestamptz | 是 |  |  |

### post

宣发排期。`(event_id, topic, channel, account)` 唯一；一个选题可有多条渠道排期，可关联素材版本、发布回执与合作权益。

| 字段 | 类型 | 可空 | 主键 | 外键 |
| --- | --- | --- | --- | --- |
| `event_id` | UUID | 否 |  | event.id |
| `topic` | varchar | 否 |  |  |
| `channel` | varchar | 否 |  |  |
| `account` | varchar | 否 |  |  |
| `asset_id` | UUID | 是 |  | asset.id |
| `scheduled_at` | timestamptz | 是 |  |  |
| `published_at` | timestamptz | 是 |  |  |
| `receipt_url` | varchar | 是 |  |  |
| `benefit_id` | UUID | 是 |  | benefit.id |
| `id` | UUID | 否 | 是 |  |
| `created_at` | timestamptz | 否 |  |  |
| `created_by` | varchar | 是 |  |  |
| `updated_at` | timestamptz | 否 |  |  |
| `deleted_at` | timestamptz | 是 |  |  |

## 项目 / 轮次 / 评分

### project

参赛项目。

| 字段 | 类型 | 可空 | 主键 | 外键 |
| --- | --- | --- | --- | --- |
| `name` | varchar | 否 |  |  |
| `track` | varchar | 否 |  |  |
| `team_name` | varchar | 是 |  |  |
| `summary` | text | 是 |  |  |
| `id` | UUID | 否 | 是 |  |
| `created_at` | timestamptz | 否 |  |  |
| `created_by` | varchar | 是 |  |  |
| `updated_at` | timestamptz | 否 |  |  |
| `deleted_at` | timestamptz | 是 |  |  |

### project_entry

参赛记录。`(event_id, project_id)` 部分唯一索引，项目通过它关联活动与赛道。

| 字段 | 类型 | 可空 | 主键 | 外键 |
| --- | --- | --- | --- | --- |
| `event_id` | UUID | 否 |  | event.id |
| `project_id` | UUID | 否 |  | project.id |
| `track` | varchar | 否 |  |  |
| `id` | UUID | 否 | 是 |  |
| `created_at` | timestamptz | 否 |  |  |
| `created_by` | varchar | 是 |  |  |
| `updated_at` | timestamptz | 否 |  |  |
| `deleted_at` | timestamptz | 是 |  |  |

### round

评审轮次。`(event_id, track, seq)` 部分唯一索引。

| 字段 | 类型 | 可空 | 主键 | 外键 |
| --- | --- | --- | --- | --- |
| `event_id` | UUID | 否 |  | event.id |
| `track` | varchar | 否 |  |  |
| `name` | varchar | 否 |  |  |
| `seq` | integer | 否 |  |  |
| `id` | UUID | 否 | 是 |  |
| `created_at` | timestamptz | 否 |  |  |
| `created_by` | varchar | 是 |  |  |
| `updated_at` | timestamptz | 否 |  |  |
| `deleted_at` | timestamptz | 是 |  |  |

### score

评分。`(round_id, project_id, judge_person_id)` 部分唯一索引且带 `is_valid` 条件：同一评委同一轮次同一项目只有一条有效评分；修改保留旧版本（`version` 递增、旧行 `is_valid=false`）。

| 字段 | 类型 | 可空 | 主键 | 外键 |
| --- | --- | --- | --- | --- |
| `round_id` | UUID | 否 |  | round.id |
| `project_id` | UUID | 否 |  | project.id |
| `judge_person_id` | UUID | 否 |  | person.id |
| `value` | integer | 否 |  |  |
| `comment` | text | 是 |  |  |
| `is_valid` | boolean | 否 |  |  |
| `version` | integer | 否 |  |  |
| `id` | UUID | 否 | 是 |  |
| `created_at` | timestamptz | 否 |  |  |
| `created_by` | varchar | 是 |  |  |
| `updated_at` | timestamptz | 否 |  |  |
| `deleted_at` | timestamptz | 是 |  |  |

## 导入 / 导出 / 审计

### import_batch

导入批次。记录文件指纹（sha256）、各类计数与状态。

| 字段 | 类型 | 可空 | 主键 | 外键 |
| --- | --- | --- | --- | --- |
| `kind` | varchar | 否 |  |  |
| `event_id` | UUID | 否 |  | event.id |
| `filename` | varchar | 否 |  |  |
| `file_sha256` | varchar | 否 |  |  |
| `status` | varchar | 否 |  |  |
| `row_count` | integer | 否 |  |  |
| `new_count` | integer | 否 |  |  |
| `update_count` | integer | 否 |  |  |
| `duplicate_count` | integer | 否 |  |  |
| `error_count` | integer | 否 |  |  |
| `id` | UUID | 否 | 是 |  |
| `created_at` | timestamptz | 否 |  |  |
| `created_by` | varchar | 是 |  |  |
| `updated_at` | timestamptz | 否 |  |  |
| `deleted_at` | timestamptz | 是 |  |  |

### import_row

导入行。保存预览分类、逐行结果与失败原因，失败行可单独重试。

| 字段 | 类型 | 可空 | 主键 | 外键 |
| --- | --- | --- | --- | --- |
| `batch_id` | UUID | 否 |  | import_batch.id |
| `line_no` | integer | 否 |  |  |
| `action` | varchar | 否 |  |  |
| `status` | varchar | 否 |  |  |
| `payload` | jsonb | 否 |  |  |
| `message` | varchar | 是 |  |  |
| `target_id` | UUID | 是 |  |  |
| `id` | UUID | 否 | 是 |  |
| `created_at` | timestamptz | 否 |  |  |
| `created_by` | varchar | 是 |  |  |
| `updated_at` | timestamptz | 否 |  |  |
| `deleted_at` | timestamptz | 是 |  |  |

### export_record

导出记录。每次导出写一条，含筛选条件、脱敏标记与行数。

| 字段 | 类型 | 可空 | 主键 | 外键 |
| --- | --- | --- | --- | --- |
| `event_id` | UUID | 否 |  | event.id |
| `actor` | varchar | 否 |  |  |
| `fmt` | varchar | 否 |  |  |
| `masked` | boolean | 否 |  |  |
| `filters` | jsonb | 否 |  |  |
| `row_count` | integer | 否 |  |  |
| `id` | UUID | 否 | 是 |  |
| `created_at` | timestamptz | 否 |  |  |
| `created_by` | varchar | 是 |  |  |
| `updated_at` | timestamptz | 否 |  |  |
| `deleted_at` | timestamptz | 是 |  |  |

### audit_log

审计日志。导入 / 导出 / 鉴权判定均留痕，`allowed` 标记是否放行。

| 字段 | 类型 | 可空 | 主键 | 外键 |
| --- | --- | --- | --- | --- |
| `actor` | varchar | 否 |  |  |
| `action` | varchar | 否 |  |  |
| `entity` | varchar | 是 |  |  |
| `entity_id` | varchar | 是 |  |  |
| `detail` | jsonb | 否 |  |  |
| `allowed` | boolean | 否 |  |  |
| `id` | UUID | 否 | 是 |  |
| `created_at` | timestamptz | 否 |  |  |
| `created_by` | varchar | 是 |  |  |
| `updated_at` | timestamptz | 否 |  |  |
| `deleted_at` | timestamptz | 是 |  |  |
