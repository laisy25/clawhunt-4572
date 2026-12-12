# EVT-10 验收逐条对照（ACCEPTANCE）

本文件把任务描述的 10 条验收逐条对到仓库里的实现与自动化用例，给出「用例名 / 命令 → 断言 → 结果」。
全部结论来自**真实执行**，不是人工推断：

- 数据库：PostgreSQL **16.9**（Windows x64，`initdb --encoding=UTF8 --locale-provider=icu --icu-locale=zh-CN`，端口 45720）
- 迁移：空库 `alembic upgrade head` → 26 张表（25 张业务表 + `alembic_version`），版本 `bd3f59bed6e5`
- 用例：`cd backend && python -m pytest`，PG 模式汇总行 **49 passed, 1 skipped**（50 个用例；被跳过的是只验证 SQLite 通道的那条，真库演练由 `test_pg_live.py` 覆盖）
  输出原文：[evidence/tests.txt](evidence/tests.txt)
- 备份恢复：[evidence/pg-restore-drill.txt](evidence/pg-restore-drill.txt)、
  [evidence/restore-drill-20261210T033845Z.json](evidence/restore-drill-20261210T033845Z.json)
- 迁移与演练数据：[evidence/pg-migration.txt](evidence/pg-migration.txt)
- 界面截图（交付方式要求的关键页面截图）：[evidence/screenshots/](evidence/screenshots/)（5 张，Playwright headless Chromium 打真实后端）
- 独立复核重跑：[evidence/review-rerun.txt](evidence/review-rerun.txt)（另起新实例与新库，从空库重走全链路，
  与上面各记录逐项对照；含接口层 HTTP 冒烟与 5 张截图的目视核对）。
  **注：该文件是上一轮（37 个用例、导出鉴权在接口层复验）的复核记录，保留原样**；
  本轮按退回意见补的导入角色控制与管理路由调整，用例与结论见下面第 5 条与「其余交付物的验证」。

命令约定（PG 模式）：单条用例用
`python -m pytest tests/<文件>::<用例名> -v`，此处不逐条重复；环境变量为
`EVT10_TEST_PG_URL` / `EVT10_TEST_PG_RESTORE_URL` / `EVT10_PG_BIN`（见 README「验证」）。

## 结论总表

| # | 验收要求 | 结论 | 用例（`backend/tests/…`） | 证据 |
| --- | --- | --- | --- | --- |
| 1 | 同一份名单文件导入两次，第二次预览与结果的新增数均为 0 | 通过 | `test_import_pipeline.py::test_same_file_twice_second_import_has_zero_new` | 用例断言 |
| 2 | 同名且无来源记录号的行不自动合并，标疑似重复并转人工核对 | 通过 | `test_import_pipeline.py::test_same_name_without_record_no_is_flagged_not_merged` | 用例断言 |
| 3 | 错误行逐行给原因，其余行正常导入；单独修正后重试成功，不重传整份文件 | 通过 | `test_import_pipeline.py::test_error_rows_reported_and_retried_individually`、`::test_retry_without_correction_keeps_row_failed` | 用例断言 |
| 4 | 有来源记录号的行再次导入是更新而非新增；来源记录号与渠道保留 | 通过 | `test_import_pipeline.py::test_update_by_record_no_keeps_source_fields` | 用例断言 |
| 5 | 导出前查权限；写导出记录与审计日志；无授权时输出脱敏值 | 通过 | `test_export_roster.py`（5 条） | 用例断言 |
| 5+ | 导入接口的角色控制：名单限运营编辑、合作记录限商务编辑（订单「依赖与先后」） | 通过 | `test_import_authz.py`（13 条） | 用例断言（真 PG + SQLite） |
| 6 | 直接写库验证三条唯一性约束 | 通过 | `test_models_constraints.py::test_participation_unique_per_event_person`、`::test_checkin_only_one_active_per_participation`、`::test_score_only_one_valid_per_judge_round_project` | 用例断言（真 PG） |
| 7 | 环节跨日移场更新同一条记录，编号不变 | 通过 | `test_models_constraints.py::test_session_cross_day_area_move_keeps_code` | 用例断言 |
| 8 | 空库一次跑通迁移；数据字典、ER 图与实际表结构一致 | 通过 | `test_migration_and_dictionary.py`（4 条）、`test_pg_live.py::test_pg_migration_on_empty_database_and_docs_match` | `evidence/pg-migration.txt` |
| 9 | 备份恢复到新库，名单/任务/权益数量与备份前一致，附演练记录 | 通过 | `test_pg_live.py::test_pg_backup_restore_drill_reconciles`（真 PG）、`test_backup_seed.py::test_backup_restore_drill_reconciles_counts`（SQLite 通道） | `evidence/restore-drill-*.json`、`evidence/pg-restore-drill.txt` |
| 10 | 演练数据脚本一次生成四场活动与 500 条名单，可重复运行 | 通过 | `test_backup_seed.py::test_seed_creates_four_events_and_500_roster_rows`、`::test_seed_is_repeatable_and_idempotent` | `evidence/pg-migration.txt` 段 [4][5] |

## 逐条说明

### 1. 同一份名单文件导入两次，第二次新增数为 0

- 用例：`tests/test_import_pipeline.py::test_same_file_twice_second_import_has_zero_new`
- 做法：同一份 `roster_csv(ROWS)` 字节流跑两次 `preview → apply_batch`。
- 断言：第一次 `new_count == 3`、`success == 3`；第二次预览 `new_count == 0`、`update_count == 3`、
  `duplicate_count == 0`；确认导入后 `second.new_count == 0`，`participation` 表仍只有 3 条有效记录。
- 结果：通过。实现依据是「来源记录号优先匹配」：`Importer._find_participation` 先按
  `participation.source_record_no` 命中即更新，因此重复导入天然幂等。

### 2. 同名无来源记录号：不合并，标疑似重复转人工核对

- 用例：`tests/test_import_pipeline.py::test_same_name_without_record_no_is_flagged_not_merged`
- 做法：先导入含 `来源记录号=R-0001 / 姓名=演示一` 的一行；再导入一行**无来源记录号、同名**的数据。
- 断言：`batch2.new_count == 0`、`batch2.duplicate_count == 1`；该行 `action == "duplicate"`、
  `status == "needs_review"`（落入 EVT-05 人工核对队列）、`message` 含「同名」；`person` 表仍只有 1 条
  「演示一」，`apply_batch` 对疑似重复行 `success == 0`，**没有自动合并**。
- 同族用例：`::test_in_file_duplicate_record_no_is_flagged`（同一文件内来源记录号重复也进人工核对）。
- 结果：通过。

### 3. 错误行逐行给原因；修正后只重试失败行

- 用例：`tests/test_import_pipeline.py::test_error_rows_reported_and_retried_individually`、
  `::test_retry_without_correction_keeps_row_failed`
- 断言：4 行中 2 行正常写入（`success == 2`），2 行落 `action="error"`：
  第 3 行 `缺少必填项：姓名`、第 4 行 `报名状态值非法：已录取`；
  `retry_failed` 只提交这两行的修正值（`line_no + 字段`），不重传文件，修正后 `success == 2`、
  `participation` 由 2 条增至 4 条、批次状态回到 `applied`。不修正直接重试则保持 `failed`。
- 结果：通过。落库用 `SAVEPOINT`（`session.begin_nested()`），单行失败只回滚该行，不影响同批其余行。

### 4. 有来源记录号再次导入 → 更新原记录，来源字段保留

- 用例：`tests/test_import_pipeline.py::test_update_by_record_no_keeps_source_fields`
- 断言：第二次导入同一 `R-0001` 后 `participation` 仍为 1 条；`source_record_no == "R-0001"`、
  `source_channel == "partner"`（渠道被更新为来源表里的新值并保留）、身份合并为 `{participant, guest}`；
  `batch2.update_count == 1`、`new_count == 0`。
- 同族用例：`::test_cooperation_import_creates_and_then_updates`（合作记录同样按来源记录号更新，
  权益数量 2 → 5 不新增行）。
- 结果：通过。

### 5. 名单导出：权限、导出记录、审计日志、脱敏

- 用例：`tests/test_export_roster.py` 全 5 条
  - `test_export_denied_without_permission_and_audited`：角色 `{viewer}` 时抛 `ExportDenied`，
    审计日志最后一条 `allowed == False`，且**没有**写 `export_record`。
  - `test_export_denied_writes_no_rows`：无角色时同样被拒，且不产生业务数据。
  - `test_export_masks_contacts_without_field_grant`：无 `phone/email` 授权时输出 `138****0001`
    与 `a***@example.test`，`meta["masked"] is True`，`export_record` 记 1 条且 `masked=True`，
    审计含 `roster.export`（判定）与 `roster.export.succeeded`（成功导出）。
  - `test_export_full_contacts_when_authorized`：有字段授权时输出完整联系方式，`masked=False`。
  - `test_export_filters_by_status_and_role`：按报名状态、身份筛选生效；`fmt=xlsx` 输出为 zip 头 `PK`。
- 结果：通过。鉴权与字段授权都走 `AuthzStub`（EVT-09 组件的桩），集成时替换实现、接口签名不变。
  接口层同样被验证（[evidence/review-rerun.txt](evidence/review-rerun.txt) 段 [12]）：不带 `X-Roles` 或只给
  `viewer` 时 `GET /api/events/{id}/exports/roster` 返回 403；给 `ops_editor` 时 200、`X-Export-Masked: true`、
  响应头带 `X-Export-Id`，导出内容手机/邮箱为 `139****1442` / `d*******@example.test` 形式。

#### 5+ 导入接口的角色控制（名单限运营编辑、合作记录限商务编辑）

订单「依赖与先后」要求「名单导入限运营编辑、合作记录导入限商务编辑（角色判断接 EVT-09）」，
并允许先用桩。这一轮用同一个 `AuthzStub` 把两个角色判断做出来，接到三个导入接口与批次读取上：

- 用例：`tests/test_import_authz.py`（13 条，`TestClient` 打真实路由，`get_db` 覆盖成测试库会话，
  SQLite 与真 PostgreSQL 同一套断言）
  - **preview**：`test_preview_import_403_without_roles`（无 `X-Roles` → 403，`import_batch` 0 行）、
    `test_preview_import_403_with_wrong_role`（`viewer` / 跨种类角色 → 403）、
    `test_preview_import_200_with_roster_role`（`ops_editor` → 200，批次落库）。
  - **confirm**：`test_confirm_import_403_without_roles`、`test_confirm_import_403_with_wrong_role`
    （403 后 `participation` 无写入、`batch.status` 仍是 `previewed`）、
    `test_confirm_import_200_with_roster_role`（200，`success == 2`，批次变 `applied`）。
  - **retry**：`test_retry_import_403_without_roles`（错误行状态不被改写）、
    `test_retry_import_403_with_wrong_role`、`test_retry_import_200_with_roster_role`（200，`success == 1`）。
  - 种类隔离：`test_cooperation_import_requires_biz_editor`（合作导入 `ops_editor` → 403 且不建批次、
    `biz_editor` → 200）、`test_retry_cooperation_batch_checks_batch_kind`
    （重试按**批次的 `import_batch.kind`** 判权限，合作批次用 `ops_editor` → 403、`biz_editor` → 200）。
  - 管理路由：`test_admin_routes_not_exposed`（`/api/admin/seed`、`/api/admin/restore-drill` 已不在路由表，
    请求落到静态挂载返回 404/405）。
  - 批次读取：`test_get_batch_requires_import_role`（`GET /api/imports/{batch_id}` 用同一套桩按批次 `kind`
    判角色：无角色 / 跨种类 → 403 且响应不含 `rows`/`payload`，对应角色 → 200）。
- 实现：`AuthzStub.can_import_roster(roles)` / `can_import_cooperation(roles)`（角色名 `ops_editor` /
  `biz_editor`，与桩里既有的 `ops_editor` 命名风格一致），接口层统一走 `can_import(kind, roles)` 分派；
  `app/main.py` 的 `_require_import_role()` 在**建批次 / 落库之前**判权限，403 时直接返回、不写任何表。
- 结果：通过。桌面端页面按模板种类带对应角色（`frontend/src/api.ts` 的 `ROLE_BY_KIND`），
  截图 05（合作记录预览）就是带 `biz_editor` 打真实接口截下来的。

### 6. 数据库约束：直接写库验证（不经过应用层判断）

- 用例：`tests/test_models_constraints.py`
  - `test_participation_unique_per_event_person`：同一 `(event, person)` 写第二条 → `IntegrityError`。
  - `test_checkin_only_one_active_participation`：同一参与记录写第二条有效签到 → `IntegrityError`；
    撤销旧签到（`revoked_at` + `revoke_reason`）后可再签，有效签到始终 1 条。
  - `test_score_only_one_valid_per_judge_round_project`：同一 `(round, project, judge)` 第二条有效评分 →
    `IntegrityError`；改评分时旧版本 `is_valid=False`、新版本 `is_valid=True`，版本号保留。
- 实现：三条都是 PostgreSQL **部分唯一索引**（`postgresql_where`），不是应用层判断：
  `uq_participation_event_person`、`uq_checkin_active_participation`（`revoked_at IS NULL AND deleted_at IS NULL`）、
  `uq_score_active`（`is_valid AND deleted_at IS NULL`）。软删后可重建同样由
  `::test_participation_soft_deleted_can_be_recreated`、`::test_soft_deleted_unique_keys_reusable` 覆盖。
- 结果：通过（SQLite 与真 PG 各跑一遍；PG 上同样被数据库拒绝）。备份恢复后这些索引仍在恢复库生效，
  见第 9 条的 `unique_constraints` 段。

### 7. 环节跨日移场：更新同一条记录，编号不变

- 用例：`tests/test_models_constraints.py::test_session_cross_day_area_move_keeps_code`
- 断言：把环节的 `held_date` 从 03-06 改到 03-07、`area_id` 从 A 改到 B 后，同一主键的记录
  `code == "SES-001"`、日期与场区已更新；再插入同活动内重复 `code` 则 `IntegrityError`
  （`uq_session_event_code` 部分唯一索引）。
- 结果：通过。

### 8. 空库迁移一次跑通；数据字典 / ER 图与实际表结构一致

- 用例：
  - `tests/test_pg_live.py::test_pg_migration_on_empty_database_and_docs_match`（**真 PostgreSQL**）：
    新建空库 → 断言 0 张表 → 子进程 `python -m alembic upgrade head` → 断言返回码 0、
    `alembic_version == bd3f59bed6e5`、实际表集合 == 25 张模型表 + `alembic_version`、
    逐表列名 == 模型列名、5 个关键部分唯一索引在 PG 里存在且 `indexdef` 带 WHERE 谓词、
    数据字典里每个 `### 表` 的字段集合 == 实际列集合、ER 图列出的表集合 == 实际表集合。
  - `tests/test_migration_and_dictionary.py`（4 条，SQLite 通道同款断言）：`test_migration_runs_on_empty_database`、
    `test_schema_after_migration_matches_dictionary_and_er`、`test_dictionary_matches_models`、
    `test_unique_indexes_are_partial_in_metadata`。
- 结果：通过。实跑记录：[evidence/pg-migration.txt](evidence/pg-migration.txt)（空库 0 表 → 26 表，版本 `bd3f59bed6e5`）。
  数据字典与 ER 图由 `python -m app.gen_docs` 从同一份模型元数据生成，用例按列级/表级比对，防止文档漂移。

### 9. 备份恢复到新库，对账一致，附演练记录

- 用例：`tests/test_pg_live.py::test_pg_backup_restore_drill_reconciles`（真 PostgreSQL）
- 做法：`scripts.restore_drill` / `app.backup.drill`：`pg_dump --format=custom` → 备份文件 →
  `pg_restore --clean --if-exists` 恢复到**第二个库** → 全量对账。
- 断言（全部为真）：
  - 备份/恢复工具版本为 `pg_dump/pg_restore (PostgreSQL) 16.x`；
  - 三类口径 `before == after`，`diff == {"roster": 0, "task": 0, "benefit": 0}`，名单 500；
  - **26 张表逐表行数差全为 0**，总行数 1091 → 1091；
  - 结构指纹（列 284 / 索引 45 / 约束 75）源库与恢复库一致；
  - 每张表内容 sha256 一致；名单、任务、权益各抽样 3 行逐字段一致；
  - 5 个关键唯一约束在恢复库里仍能拦住重复写入：对每张表做一次
    `INSERT INTO <表> SELECT gen_random_uuid(), <其余列> FROM <表> WHERE <部分索引谓词> LIMIT 1`，
    期望被唯一索引拒绝；报告里逐条记 `blocked`、`predicate` 与数据库返回的约束名
    （`rows_copied` 记 0 是因为整个 INSERT 被拒、事务回滚，不是「没复制行」）；
  - 恢复库里 500 条参与记录、4 场活动、`alembic_version` 也是 `bd3f59bed6e5`。
- 同族用例：`tests/test_backup_seed.py::test_backup_restore_drill_reconciles_counts`（SQLite 通道共用同一套
  对账逻辑；PG 模式下跳过，因为真库演练已由 `test_pg_live.py` 覆盖）、
  `::test_reconcile_report_detects_mismatch`（对账能发现 -2 的差异）、`::test_counts_scope_by_event`（按活动统计）。
- 证据：
  [evidence/pg-restore-drill.txt](evidence/pg-restore-drill.txt)（命令 + 摘要）、
  [evidence/restore-drill-20261210T033845Z.json](evidence/restore-drill-20261210T033845Z.json)（完整对账报告）、
  [evidence/evt10-20261210T033843Z.dump](evidence/evt10-20261210T033843Z.dump)（演练实际使用的备份文件）。
- 结果：通过，`consistent: true`。**此前 evidence 目录里那份 `restore-drill-20261209T163700Z.json` 是 SQLite 通道
  的记录，已删除**；现在 `restore-drill-*.json` 只有真 PostgreSQL 这一份。

### 10. 演练数据：一次生成四场活动 + 500 条名单，可重复运行

- 用例：`tests/test_backup_seed.py::test_seed_creates_four_events_and_500_roster_rows`、
  `::test_seed_is_repeatable_and_idempotent`
- 断言：4 场活动（1 场 `date_tbd`、1 场三天跨 3 个场区、主办与协办都有）、`roster_rows_created == 500`、
  500 个人员（含同名人员）、参与记录 ≥ 500 且 143 条为多身份、权益 ≥ 4、任务 ≥ 12、项目 ≥ 6、轮次 2；
  第二次运行 `roster_rows_created == 0`，10 张表行数逐表不变（幂等键见 `app/seed.py` 顶部注释）。
- 实跑：真 PG 上一次生成 1091 行，逐表行数见 [evidence/pg-migration.txt](evidence/pg-migration.txt) 段 [5]。
- 结果：通过。

## 其余交付物的验证

| 交付物 | 验证方式 | 结果 |
| --- | --- | --- |
| 两类导入模板（xlsx/csv，表头同飞书导出） | `test_import_pipeline.py::test_shipped_templates_parse_and_validate`：直接解析 `backend/templates/*.csv`，逐行校验无错 | 通过 |
| xlsx 与 csv 结果一致 | `::test_xlsx_and_csv_produce_same_preview` | 通过 |
| 损坏/空文件被拒 | `::test_preview_rejects_unparseable_file`（抛 `ImportParseError`） | 通过 |
| 数据字典（含 ER 图、字段说明、编号规则） | 第 8 条用例 + `python -m app.gen_docs` 可重新生成 | 通过 |
| 桌面端导入页面（React + TS，简体中文） | `frontend/` 源码 + `frontend/dist`；后端在 dist 存在时挂在 `/`，同一端口调 `/api/*`；页面按模板种类带 `ops_editor` / `biz_editor` | 已构建，5 张实拍截图见下 |
| 管理操作（演练数据 / 恢复演练） | 命令行入口 `python -m scripts.seed_drills`、`python -m scripts.restore_drill`；HTTP 侧无 `/api/admin/*`（`test_import_authz.py::test_admin_routes_not_exposed`） | 通过 |
| FastAPI 服务 | `app/main.py` 暴露预览/确认/重试/批次查询/导出 5 组路由；演练数据与恢复演练**只提供命令行入口**（`scripts/seed_drills.py`、`scripts/restore_drill.py`），不随服务暴露 | 可用 |

## 界面截图（交付方式要求的「关键页面截图」）

5 张实拍图在 [evidence/screenshots/](evidence/screenshots/)，用 Playwright headless Chromium 打
**真实后端**（真实预览/确认/重试接口，库为 PostgreSQL 16.9 + 500 条演练名单）逐态截取，
说明、视口（1280×960，device_scale_factor=2，full_page）与 sha256 见
[manifest.txt](evidence/screenshots/manifest.txt)；复跑脚本 `backend/scripts/capture_screenshots.py`。

| 截图 | 对应验收 | 内容 |
| --- | --- | --- |
| [01-upload.png](evidence/screenshots/01-upload.png) | 导入管线入口 | 填活动、选模板、选本地 xlsx/csv |
| [02-preview.png](evidence/screenshots/02-preview.png) | AC1–AC4 | 预览 7 行：新增 2 / 更新 2 / 疑似重复 1（转人工核对）/ 错误 2，逐行原因 |
| [03-receipt.png](evidence/screenshots/03-receipt.png) | AC1、AC3 | 逐行回执：成功 4、失败 0、跳过 3（疑似重复与错误行未写入） |
| [04-retry.png](evidence/screenshots/04-retry.png) | AC3 | 只提交第 6、7 行修正值重试，回执成功 2 行，不重传文件；输入框示例按本批次真实失败行号（6）生成，不写死行号 |
| [05-cooperation-preview.png](evidence/screenshots/05-cooperation-preview.png) | 合作记录导入 | 第二类模板预览：机构 + 合作阶段 + 权益，2 行新增 |

## 与投标时相比，这一轮补了什么

| 项目 | 投标时状态 | 这一轮 |
| --- | --- | --- |
| AC9 备份恢复 | 只有 SQLite 文件复制通道跑的「恢复演练」，不是 `pg_dump/pg_restore` | 真 PostgreSQL 16.9 上 `pg_dump -Fc` → `pg_restore --clean` → 全量对账，`consistent: true`，并保留备份文件与 JSON |
| `app/backup.py` PG 通道 | 把 SQLAlchemy URL（`postgresql+psycopg://…`）直接交给 `pg_dump/pg_restore`，二者不认这个方言后缀；工具也不在 PATH 时无法定位 | 改为解析 URL 后传 `-h/-p/-U/-d` 并用 `PGPASSWORD`，新增 `EVT10_PG_BIN` 定位工具；两条命令都记录进报告 |
| 对账口径 | 只统计名单/任务/权益三类行数 | 增加 26 张表逐表行数差、结构指纹（列/索引/约束）、逐表内容 sha256、抽样逐字段比对、关键唯一约束在恢复库的写入验证 |
| AC8 迁移 | 只在 SQLite 上验证 | 新增真 PG 空库用例（0 表 → 26 表），并把数据字典比对从「表名」提升到「列级」 |
| AC2 人工核对 | 只断言 `action == duplicate` | 增加 `status == "needs_review"`（与 EVT-05 核对队列的约定） |
| AC3 逐行回执 | `skipped` 只统计应用集合内的跳过，回执看不出「7 行为何只写入 4 行」 | 疑似重复与错误行计入 `skipped`，回执变成「成功 4、失败 0、跳过 3」，并加断言 |
| 导入模板 | 有文件、无用例 | 新增模板解析与逐行校验用例 |
| 关键页面截图 | 投标时没有截图 | Playwright headless Chromium 打真实后端实拍 5 张 + `scripts/capture_screenshots.py` 复跑脚本 |
| README | 写了「本机没有 PostgreSQL 二进制」，与事实不符 | 改为真 PG 16.9 实跑记录与复跑步骤 |

## 复跑

见 README「验证」一节。最短路径（已有实例与四个库）：

```bash
cd backend
set DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:45720/evt10
set RESTORE_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:45720/evt10_restore
set EVT10_TEST_PG_URL=postgresql+psycopg://postgres@127.0.0.1:45720/evt10_test
set EVT10_TEST_PG_RESTORE_URL=postgresql+psycopg://postgres@127.0.0.1:45720/evt10_test_restore
set EVT10_PG_BIN=<PostgreSQL bin 目录>
python -m alembic upgrade head
python -m scripts.seed_drills --roster 500
python -m scripts.restore_drill --report-dir ../evidence
python -m pytest --basetemp=./.pytest-tmp     # 受限环境下 pg_dump 只能写工作区，见 README「验证」
```

本轮实跑汇总行（原样见 [evidence/tests.txt](evidence/tests.txt)）：

```
连真 PostgreSQL 16.9： 49 passed, 1 skipped in 47.11s   （50 个用例）
SQLite 本地通道：      48 passed, 2 skipped in 18.68s
```
