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
  app/exporter.py        名单导出：导前鉴权（EVT-09 桩）、字段脱敏、导出记录、审计日志
  app/backup.py          备份、恢复、全量对账（pg_dump/pg_restore；SQLite 通道仅供本地测试）
  app/seed.py            演练数据：4 场活动 + 500 条名单 + 合作/权益/任务/班次/项目（可重复运行）
  app/main.py            FastAPI 路由
  app/gen_docs.py        从模型元数据生成数据字典与 ER 图（保证文档=表结构）
  alembic/               Alembic 基线迁移（PostgreSQL 空库一次跑通）
  templates/             两类导入模板（csv，表头同飞书表格导出）
  scripts/               seed_drills.py（演练数据）、restore_drill.py（备份恢复演练）、
                         pg_inventory.py（实例/迁移版本/逐表行数清单）、
                         capture_screenshots.py（Playwright 实拍导入页面）
  tests/                 37 个自动化用例（含真 PostgreSQL 用例 test_pg_live.py）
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
| [04-retry.png](evidence/screenshots/04-retry.png) | 失败行单独修正后重试：只提交第 6、7 行，回执成功 2 行，不重传整份文件 |
| [05-cooperation-preview.png](evidence/screenshots/05-cooperation-preview.png) | 第二类模板：合作记录导入预览（机构 + 合作阶段 + 权益） |

复跑截图（需要 `pip install playwright && playwright install chromium`）：

```bash
cd backend
python scripts/capture_screenshots.py --base-url http://127.0.0.1:8000 --event-id <EVT-2026-01 的活动 UUID>
```

## 验证

```bash
cd backend
python -m pytest                                                       # 35 passed, 2 skipped（37 个用例，PG 专用的 2 条自动跳过）
python -m app.gen_docs                                                 # 重新生成数据字典与 ER 图
```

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
python -m pytest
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
| GET | `/api/imports/{batch_id}` | 批次与逐行状态 |
| GET | `/api/events/{event_id}/exports/roster?fmt=csv\|xlsx&status=&role=` | 名单导出（鉴权+脱敏+留痕） |
| POST | `/api/admin/seed` | 生成演练数据 |
| POST | `/api/admin/restore-drill` | 备份恢复对账（PostgreSQL：`pg_dump`/`pg_restore`，需 `RESTORE_DATABASE_URL`；本地 SQLite 通道同样可用） |

身份用请求头 `X-Actor` / `X-Roles` 传入；权限判定走 `app/exporter.py` 的 `AuthzStub`，即 EVT-09 鉴权组件的桩。
**不带 `X-Roles` 的请求按「无任何角色」处理**（导出直接被 403 拒绝，也不写导出记录）；桌面端页面自己带
`X-Roles: ops_editor`。接口层的行为可用 curl 复验，复核记录见
[evidence/review-rerun.txt](evidence/review-rerun.txt) 段 [12]。`/api/admin/*` 两个运维入口本单没有加鉴权，只应在内网/本机使用。

## 与其它工单的对接点

| 对接对象 | 本单现状 | 集成时替换 |
| --- | --- | --- |
| EVT-09 鉴权 | `exporter.AuthzStub`（`can_export_roster` / `can_read_field`） | 换成真实鉴权组件，接口签名不变 |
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
