# EVT-10 线下活动管理系统 · 数据模型与导入导出

本仓库交付 EVT-10 一个工单：**基线数据模型 + 导入管线 + 名单导出 + 备份恢复 + 演练数据**。
技术栈：Python 3.11+ / FastAPI / SQLAlchemy 2 / Alembic / PostgreSQL 16；前端 React + TypeScript（简体中文，桌面端管理页）。

验收逐条对照见 [ACCEPTANCE.md](ACCEPTANCE.md)；备份恢复是**真 PostgreSQL 16.9 实跑**，记录在 [evidence/pg-restore-drill.txt](evidence/pg-restore-drill.txt)。
另有一份**独立复核重跑记录** [evidence/review-rerun.txt](evidence/review-rerun.txt)：复核者另起新实例与新库，从空库重走
迁移 → 灌数 → 备份 → 恢复 → 对账 → 全套用例，数字与交付记录逐项对照（只有 dump 字节数因导出时刻不同而不同）。
桌面端导入页面有 5 张实拍截图：[evidence/screenshots/](evidence/screenshots/)（Playwright headless Chromium，打真实后端）。

## 目录

```
backend/
  app/models.py          基线数据模型（25 张表，部分唯一索引，CHECK 约束）
  app/db.py              引擎与会话（连接串只从环境变量 DATABASE_URL 读取）
  app/importer.py        名单/合作两类模板的 xlsx+csv 导入：预览、确认、逐行回执、单行重试
  app/exporter.py        EVT-09 鉴权桩（导入按角色控制 + 导出鉴权）、字段脱敏、导出记录、审计日志
  app/backup.py          备份、恢复、全量对账（pg_dump/pg_restore；SQLite 通道仅供本地测试）
  app/seed.py            演练数据：4 场活动 + 500 条名单 + 合作/权益/任务/班次/项目（可重复运行）
  app/main.py            FastAPI 路由（导入三类接口按 kind 判角色；管理操作只走命令行）
  app/gen_docs.py        从模型元数据生成数据字典与 ER 图（保证文档=表结构）
  alembic/               Alembic 基线迁移（PostgreSQL 空库一次跑通）
  templates/             两类导入模板（csv，表头同飞书表格导出）
  scripts/               seed_drills.py（演练数据）、restore_drill.py（备份恢复演练）、
                         pg_inventory.py（实例/迁移版本/逐表行数清单）、
                         capture_screenshots.py（Playwright 实拍导入页面）
  tests/                 50 个自动化用例（含真 PostgreSQL 用例 test_pg_live.py、导入角色控制 test_import_authz.py）
frontend/                桌面端导入页面（上传、预览、回执、重试、导出），dist/ 已构建
docs/                    数据字典、ER 图
evidence/                测试输出、迁移与备份恢复实跑记录、页面截图
```

## 运行

```bash
cd backend
python -m venv .venv && .venv/Scripts/activate        # Windows
pip install "fastapi>=0.111" "sqlalchemy>=2.0" "alembic>=1.13" openpyxl pytest "psycopg[binary]" uvicorn

set DATABASE_URL=postgresql+psycopg://evt:evt@127.0.0.1:5432/evt10    # cmd；bash 用 export，PowerShell 用 $env:DATABASE_URL=
python -m alembic upgrade head                                        # 空库一次建表
python -m scripts.seed_drills --roster 500                            # 演练数据（可重复跑）
python -m uvicorn app.main:app --port 8000                            # 接口
```

本机已用 **PostgreSQL 16.9** 实跑（Windows x64，`initdb --encoding=UTF8 --locale-provider=icu
--icu-locale=zh-CN`，端口 45720），空库 `alembic upgrade head` 后为 **26 张表**
（25 张业务表 + `alembic_version`），迁移版本 `bd3f59bed6e5`。实跑记录：

| 记录 | 内容 |
| --- | --- |
| [evidence/pg-migration.txt](evidence/pg-migration.txt) | 空库 0 张表 → 迁移 26 张表 → 灌入演练数据 1091 行，含每一步命令的原样输出 |
| [evidence/pg-restore-drill.txt](evidence/pg-restore-drill.txt) | `pg_dump -Fc` → `pg_restore --clean` 到第二个库的完整对账摘要与命令 |
| [evidence/restore-drill-20261210T033845Z.json](evidence/restore-drill-20261210T033845Z.json) | 对账报告：三类口径 diff 全 0、26 张表逐表行数差全 0、结构/内容/唯一约束全一致 |
| [evidence/evt10-20261210T033843Z.dump](evidence/evt10-20261210T033843Z.dump) | 本次演练实际使用的 `pg_dump` 备份文件（自定义格式，107122 字节，sha256 与 `pg-restore-drill.txt` 记录一致） |
| [evidence/tests.txt](evidence/tests.txt) | 连真 PostgreSQL 跑完整套用例的输出 |
| [evidence/review-rerun.txt](evidence/review-rerun.txt) | 独立复核重跑：新实例、新库、从空库重走全链路，与上面各记录逐项对照 |

`DATABASE_URL` 缺省为 `sqlite+pysqlite:///./evt10.db`，只用于无数据库服务时的本地调试；
**验收与对账一律以 PostgreSQL 为准**（部分唯一索引、`pg_dump/pg_restore` 都只在真库上有意义）。

前端：

```bash
cd frontend
npm install
npm run build      # 产物在 frontend/dist（已随仓库提供）
npm run dev        # http://127.0.0.1:5173，/api 代理到 8000
```

`frontend/dist` 存在时，后端 `app/main.py` 会把它挂在 `/`：`uvicorn app.main:app --port 8000`
打开 <http://127.0.0.1:8000/> 就是管理页，同一端口调用 `/api/*`（截图就是这么跑的）。

## 界面截图

5 张实拍图在 [evidence/screenshots/](evidence/screenshots/)，说明、视口与 sha256 见
[manifest.txt](evidence/screenshots/manifest.txt)。页面打的是真实后端（真实预览/确认/重试接口），不是静态 mock。

| 截图 | 内容 |
| --- | --- |
| [01-upload.png](evidence/screenshots/01-upload.png) | 导入页初始态：填入活动、选择名单模板与本地 xlsx/csv 文件 |
| [02-preview.png](evidence/screenshots/02-preview.png) | 预览结果：7 行分为新增 2 / 更新 2 / 疑似重复 1（转人工核对）/ 错误 2，逐行给原因 |
| [03-receipt.png](evidence/screenshots/03-receipt.png) | 确认导入后的逐行回执：成功 4 行、失败 0 行、跳过 3 行 |
| [04-retry.png](evidence/screenshots/04-retry.png) | 失败行单独修正后重试：只提交第 6、7 行，回执成功 2 行，不重传整份文件；输入框示例按本批次真实失败行号（6）生成，不写死行号 |
| [05-cooperation-preview.png](evidence/screenshots/05-cooperation-preview.png) | 第二类模板：合作记录导入预览（机构 + 合作阶段 + 权益） |

复跑截图（需要 `pip install playwright && playwright install chromium`）：

```bash
cd backend
python scripts/capture_screenshots.py --base-url http://127.0.0.1:8000 --event-id <EVT-2026-01 的活动 UUID>
```

## 验证

```bash
cd backend
python -m pytest                                                       # 48 passed, 2 skipped（50 个用例，PG 专用的 2 条自动跳过）
python -m app.gen_docs                                                 # 重新生成数据字典与 ER 图
```

导入角色控制的新增用例（`tests/test_import_authz.py`，13 条，SQLite 与真 PG 上同一套断言）：

| 用例 | 覆盖 |
| --- | --- |
| `::test_preview_import_403_without_roles` | `preview` 无 `X-Roles` → 403，且不建批次 |
| `::test_preview_import_403_with_wrong_role` | `preview` 给 `viewer` / 跨种类角色 → 403 |
| `::test_preview_import_200_with_roster_role` | `preview` 给 `ops_editor` → 200，批次落库 |
| `::test_confirm_import_403_without_roles` | `confirm` 无角色 → 403，`participation` 无写入、批次不推进 |
| `::test_confirm_import_403_with_wrong_role` | `confirm` 给 `viewer` → 403 |
| `::test_confirm_import_200_with_roster_role` | `confirm` 给 `ops_editor` → 200，`success == 2` |
| `::test_retry_import_403_without_roles` | `retry` 无角色 → 403，错误行状态不被改写 |
| `::test_retry_import_403_with_wrong_role` | `retry` 给 `viewer` → 403 |
| `::test_retry_import_200_with_roster_role` | `retry` 给 `ops_editor` → 200，`success == 1` |
| `::test_cooperation_import_requires_biz_editor` | 合作记录导入：`ops_editor` → 403（且不建批次）、`biz_editor` → 200 |
| `::test_retry_cooperation_batch_checks_batch_kind` | 重试按**批次 kind** 判角色：合作批次用 `ops_editor` → 403、`biz_editor` → 200 |
| `::test_get_batch_requires_import_role` | `GET /api/imports/{id}` 与导入同一套角色：无角色 / 跨种类 → 403（响应不含 `rows`/`payload`），对应角色 → 200 |
| `::test_admin_routes_not_exposed` | `/api/admin/seed`、`/api/admin/restore-drill` 已不在路由表里（404/405） |

连真 PostgreSQL（推荐，也是交付时用的那次）。下面按 Windows `cmd` 写，bash 用 `export`、PowerShell 用
`$env:NAME=值`；变量名与代码里读的一致（`app/db.py`、`app/backup.py`、`tests/conftest.py`、`tests/test_pg_live.py`）：

```bash
# 1) 起一个实例（示例：16.9，ICU 中文 locale，端口 45720）
initdb -D <data> -U postgres -A trust --encoding=UTF8 --locale-provider=icu --icu-locale=zh-CN --locale=C
pg_ctl -D <data> -l <log> -o "-p 45720 -h 127.0.0.1" -w start
createdb -h 127.0.0.1 -p 45720 -U postgres evt10
createdb -h 127.0.0.1 -p 45720 -U postgres evt10_restore
createdb -h 127.0.0.1 -p 45720 -U postgres evt10_test
createdb -h 127.0.0.1 -p 45720 -U postgres evt10_test_restore

# 2) 空库迁移 + 演练数据 + 清单
set DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:45720/evt10
python -m alembic upgrade head
python -m scripts.seed_drills --roster 500
python -m scripts.pg_inventory

# 3) 备份 → 恢复到第二个库 → 对账（pg_dump/pg_restore 真跑）
set RESTORE_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:45720/evt10_restore
set EVT10_PG_BIN=<PostgreSQL bin 目录>          # pg_dump/pg_restore 不在 PATH 时
python -m scripts.restore_drill --report-dir ../evidence

# 4) 整套用例连真库跑一遍（PG 专用用例在 test_pg_live.py，不设下面这些变量则自动跳过）
set EVT10_TEST_PG_URL=postgresql+psycopg://postgres@127.0.0.1:45720/evt10_test
set EVT10_TEST_PG_RESTORE_URL=postgresql+psycopg://postgres@127.0.0.1:45720/evt10_test_restore
python -m pytest --basetemp=./.pytest-tmp     # 49 passed, 1 skipped（50 个用例）
```

`scripts/restore_drill.py` 的 `--workdir` 可指定备份文件的临时落点。某些受限环境（进程只能写工作区）
下 `pg_dump` 无法写系统临时目录，此时传一个工作区内目录即可；普通环境不传就走系统临时目录。
同理，这类环境跑 pytest 可加 `--basetemp=./.pytest-tmp`，让用例的临时目录落在工作区内 ——
否则 `test_pg_backup_restore_drill_reconciles` 会报
`pg_dump: error: could not open output file "...\\Temp\\pytest-of-...\\evt10-....dump": Permission denied`
（这是环境限制，不是代码问题；复核记录见 [evidence/review-rerun.txt](evidence/review-rerun.txt) 段 [13]）。

## 接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/events/{event_id}/imports/{roster\|cooperation}/preview?filename=` | 上传并预览，返回新增/更新/疑似重复/错误分类 |
| POST | `/api/imports/{batch_id}/confirm` | 确认导入，逐行回执（成功/失败+原因） |
| POST | `/api/imports/{batch_id}/retry` | 只提交修正后的行重试，不重传整份文件 |
| GET | `/api/imports/{batch_id}` | 批次与逐行状态（按批次 kind 判导入角色，无权限 403） |
| GET | `/api/events/{event_id}/exports/roster?fmt=csv\|xlsx&status=&role=` | 名单导出（鉴权+脱敏+留痕） |

身份用请求头 `X-Actor` / `X-Roles` 传入；权限判定走 `app/exporter.py` 的 `AuthzStub`，即 EVT-09 鉴权组件的桩。
**不带 `X-Roles` 的请求按「无任何角色」处理**：导出一律 403；导入的预览 / 确认 / 重试以及批次读取也一律 403，
且**不建批次、不写任何表、不返回行数据**。

导入的角色按 `kind` 分开（角色名沿用桩里 `ops_editor` 的命名风格）：

| 导入种类 | 接口 | 需要的角色 | `AuthzStub` 方法 |
| --- | --- | --- | --- |
| 名单（roster） | `preview` / `confirm` / `retry` | 运营编辑 `ops_editor` | `can_import_roster(roles)` |
| 合作记录（cooperation） | `preview` / `confirm` / `retry` | 商务编辑 `biz_editor` | `can_import_cooperation(roles)` |

`confirm` / `retry` 用的是**批次自己的 `kind`**（`import_batch.kind`），不是调用方自报的种类，
所以合作批次的确认与重试同样只有 `biz_editor` 能过。接口层统一调用 `AuthzStub.can_import(kind, roles)` 分派。
桌面端页面按模板种类带对应角色：名单模板带 `ops_editor`，合作模板带 `biz_editor`（见 `frontend/src/api.ts`）。

### 管理操作只提供命令行入口

演练数据与备份恢复演练**不随服务暴露**，只保留脚本入口，需要本机 shell 权限才能执行：

```bash
cd backend
python -m scripts.seed_drills --roster 500                       # 生成演练数据（可重复运行）
python -m scripts.restore_drill --report-dir ../evidence         # pg_dump → pg_restore → 对账
```

原先的 `POST /api/admin/seed` / `POST /api/admin/restore-drill` 已从 FastAPI 应用里移除
（`app/main.py` 不再注册这两个路由，验收用例 `test_import_authz.py::test_admin_routes_not_exposed`
断言 `/api/*` 下已无 `/admin` 路径）。理由：这两个入口会整库写入 / 整库恢复，放在随服务暴露的
HTTP 路由上等于把高危运维操作交给任何能访问端口的人；给它们加个弱鉴权不如直接不给入口。

## 与其它工单的对接点

| 对接对象 | 本单现状 | 集成时替换 |
| --- | --- | --- |
| EVT-09 鉴权 | `exporter.AuthzStub`（`can_export_roster` / `can_read_field` / `can_import_roster` / `can_import_cooperation`） | 换成真实鉴权组件，接口签名不变 |
| EVT-05 参与记录 | 导入直接写本单 `participation` 表 | 改为调用 EVT-05 的参与记录接口（同名函数 `_apply_roster_row`） |
| EVT-02 合作接口 | 导入直接写 `cooperation` / `benefit` | 改为调用 EVT-02 合作接口（`_apply_cooperation_row`） |
| 名单核对界面 | 疑似重复行落 `import_row.status='needs_review'` | EVT-05 核对界面读取该队列，回写合并结果 |
| 角色与授权表 | 数据字典已收录，表由 EVT-09 定义 | 集成时对齐字段 |

## 数据与合规

全部演示数据虚构（`example.test` 邮箱、`139` 开头占位手机号），不含真实个人信息或机构信息。
备份恢复基于 PostgreSQL 自带 `pg_dump -Fc` / `pg_restore --clean`（见上文实跑记录）；
SQLite 通道只用于本地调试，对账逻辑与 PostgreSQL 通道共用同一套代码。

## 已知边界

- 本单只写本单表，EVT-05/EVT-02 的接口行为不在范围内。
- 断网补录表不走本导入管线（属 EVT-05）。
- 前端交付源码、构建配置与 `dist` 产物，未附 `node_modules`。
- **导入预览不脱敏**：`preview` 返回的逐行 `payload` 是姓名/手机/邮箱原文，只给对该 `kind`
  有导入权限的角色看（无权限 403）；字段级脱敏属 EVT-09/EVT-05 的授权范围，本单不做。
- **被拒的导入请求不写审计**：403 的预览 / 确认 / 重试 / 批次读取不留审计记录（避免被误读成导入已发生）；
  审计日志目前只覆盖导出（含被拒导出）。
- **CORS 全开 + 角色由客户端自称**：`allow_origins=["*"]`，`X-Actor` / `X-Roles` 由调用方自己填，
  任何人改了请求头就能自称角色。这是 EVT-09 真实鉴权组件接入前的桩，不能当生产鉴权用。
