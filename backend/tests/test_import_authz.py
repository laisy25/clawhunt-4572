"""导入接口的角色控制（订单「依赖与先后」：名单导入限运营编辑、合作记录导入限商务编辑）。

三个端点（preview / confirm / retry）各覆盖三态：**无角色 403、错误角色 403、正确角色 200**；
403 时不得留下批次、也不得写业务数据。角色判断接的是 `app/exporter.py` 的 `AuthzStub`
（EVT-09 鉴权组件的桩），角色名与该桩既有命名一致：`ops_editor` / `biz_editor`。

接口层用 FastAPI `TestClient` 打真实路由，`get_db` 覆盖成测试库会话（SQLite 或真 PostgreSQL 同一套断言）。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import importer
from app.db import get_db
from app.main import app
from app.models import ImportBatch, ImportRow, Participation
from conftest import roster_csv

ROSTER_ROWS = [
    {"来源记录号": "R-A001", "姓名": "鉴权一", "手机": "13900000011", "身份": "参与者",
     "报名状态": "已确认", "来源渠道": "feishu"},
    {"来源记录号": "R-A002", "姓名": "鉴权二", "手机": "13900000012", "身份": "志愿者",
     "报名状态": "待确认", "来源渠道": "feishu"},
]
COOP_HEADER = ["来源记录号", "机构名称", "合作阶段", "权益编号", "权益名称", "权益单位", "权益数量", "来源渠道"]
COOP_ROWS = [{"来源记录号": "C-A001", "机构名称": "鉴权机构甲", "合作阶段": "已签约",
              "权益编号": "BEN-A-01", "权益名称": "展位", "权益单位": "个", "权益数量": "1",
              "来源渠道": "partner"}]
# 缺姓名 → 预览阶段就落成 error 行，供重试端点用
RETRY_ROWS = [ROSTER_ROWS[0], {"来源记录号": "R-A003", "姓名": "", "身份": "参与者",
                               "报名状态": "已确认"}]


def coop_csv(rows: list[dict]) -> bytes:
    return roster_csv(rows, header=COOP_HEADER)


def hdrs(roles: str | None) -> dict[str, str]:
    """roles=None 表示请求头里完全没有 X-Roles，即「无任何角色」。"""
    out = {"X-Actor": "tester"}
    if roles is not None:
        out["X-Roles"] = roles
    return out


@pytest.fixture()
def client(session):
    def _override():
        yield session

    app.dependency_overrides[get_db] = _override
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def _count(session, model) -> int:
    return int(session.scalar(select(func.count()).select_from(model)) or 0)


def _preview(client, event, *, kind: str = "roster", data: bytes | None = None,
             roles: str | None = "ops_editor"):
    body = data if data is not None else (roster_csv(ROSTER_ROWS) if kind == importer.ROSTER
                                          else coop_csv(COOP_ROWS))
    return client.post(f"/api/events/{event.id}/imports/{kind}/preview?filename={kind}.csv",
                       content=body, headers=hdrs(roles))


def _batch(session, event, *, kind: str = "roster", rows: list[dict] | None = None):
    """直接走服务层建一个批次（不经过接口），供 confirm / retry 的鉴权用例用。"""
    payload = roster_csv(rows or ROSTER_ROWS) if kind == importer.ROSTER else coop_csv(COOP_ROWS)
    batch = importer.preview(session, kind, event.id, f"{kind}.csv", payload, actor="pytest")
    session.commit()
    return batch


# ---------------------------------------------------------------- preview
def test_preview_import_403_without_roles(client, session, event):
    resp = _preview(client, event, roles=None)
    assert resp.status_code == 403, resp.text
    assert "ops_editor" in resp.json()["detail"]
    assert _count(session, ImportBatch) == 0  # 没有留下批次


def test_preview_import_403_with_wrong_role(client, session, event):
    # viewer 与「合作记录的商务编辑」都不是名单导入的角色
    for role in ("viewer", "biz_editor"):
        resp = _preview(client, event, roles=role)
        assert resp.status_code == 403, (role, resp.text)
    assert _count(session, ImportBatch) == 0


def test_preview_import_200_with_roster_role(client, session, event):
    resp = _preview(client, event, roles="ops_editor")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["kind"] == "roster"
    assert body["counts"]["rows"] == 2 and body["counts"]["new"] == 2
    assert _count(session, ImportBatch) == 1


# ---------------------------------------------------------------- confirm
def test_confirm_import_403_without_roles(client, session, event):
    batch = _batch(session, event)
    resp = client.post(f"/api/imports/{batch.id}/confirm", headers=hdrs(None))
    assert resp.status_code == 403, resp.text
    assert _count(session, Participation) == 0
    session.refresh(batch)
    assert batch.status == "previewed"  # 批次状态没有被推进


def test_confirm_import_403_with_wrong_role(client, session, event):
    batch = _batch(session, event)
    resp = client.post(f"/api/imports/{batch.id}/confirm", headers=hdrs("viewer"))
    assert resp.status_code == 403, resp.text
    assert _count(session, Participation) == 0
    session.refresh(batch)
    assert batch.status == "previewed"


def test_confirm_import_200_with_roster_role(client, session, event):
    batch = _batch(session, event)
    resp = client.post(f"/api/imports/{batch.id}/confirm", headers=hdrs("ops_editor"))
    assert resp.status_code == 200, resp.text
    assert resp.json()["result"]["success"] == 2
    assert _count(session, Participation) == 2
    session.refresh(batch)
    assert batch.status == "applied"


# ---------------------------------------------------------------- retry
def test_retry_import_403_without_roles(client, session, event):
    batch = _batch(session, event, rows=RETRY_ROWS)
    body = {"rows": [{"line_no": 3, "name": "修正丙", "source_record_no": "R-A003",
                      "registration_status": "confirmed"}]}
    resp = client.post(f"/api/imports/{batch.id}/retry", json=body, headers=hdrs(None))
    assert resp.status_code == 403, resp.text
    assert _count(session, Participation) == 0
    failed = session.scalar(select(ImportRow).where(ImportRow.batch_id == batch.id,
                                                    ImportRow.line_no == 3))
    assert failed.action == "error" and failed.status == "pending"  # 行没有被改写


def test_retry_import_403_with_wrong_role(client, session, event):
    batch = _batch(session, event, rows=RETRY_ROWS)
    body = {"rows": [{"line_no": 3, "name": "修正丙", "source_record_no": "R-A003",
                      "registration_status": "confirmed"}]}
    resp = client.post(f"/api/imports/{batch.id}/retry", json=body, headers=hdrs("viewer"))
    assert resp.status_code == 403, resp.text
    assert _count(session, Participation) == 0


def test_retry_import_200_with_roster_role(client, session, event):
    batch = _batch(session, event, rows=RETRY_ROWS)
    body = {"rows": [{"line_no": 3, "name": "修正丙", "source_record_no": "R-A003",
                      "registration_status": "confirmed"}]}
    resp = client.post(f"/api/imports/{batch.id}/retry", json=body, headers=hdrs("ops_editor"))
    assert resp.status_code == 200, resp.text
    assert resp.json()["result"]["success"] == 1
    assert _count(session, Participation) == 1


# ---------------------------------------------------------------- 两类导入的角色互不通用
def test_cooperation_import_requires_biz_editor(client, session, event):
    denied = _preview(client, event, kind="cooperation", roles="ops_editor")
    assert denied.status_code == 403, denied.text  # 运营编辑不能导合作记录
    assert "biz_editor" in denied.json()["detail"]
    assert _count(session, ImportBatch) == 0

    ok = _preview(client, event, kind="cooperation", roles="biz_editor")
    assert ok.status_code == 200, ok.text
    assert ok.json()["kind"] == "cooperation"
    assert _count(session, ImportBatch) == 1


def test_retry_cooperation_batch_checks_batch_kind(client, session, event):
    """重试按**批次的 kind** 判权限：合作批次不能拿运营编辑的角色去重试。"""
    batch = _batch(session, event, kind=importer.COOPERATION)
    body = {"rows": [{"line_no": 2, "org_name": "鉴权机构甲", "stage": "signed",
                      "benefit_code": "BEN-A-01", "benefit_quantity": 1}]}
    denied = client.post(f"/api/imports/{batch.id}/retry", json=body, headers=hdrs("ops_editor"))
    assert denied.status_code == 403, denied.text

    ok = client.post(f"/api/imports/{batch.id}/retry", json=body, headers=hdrs("biz_editor"))
    assert ok.status_code == 200, ok.text
    assert ok.json()["result"]["success"] == 1


# ---------------------------------------------------------------- 读取批次也按 kind 判权限
def test_get_batch_requires_import_role(client, session, event):
    """GET 批次同样只给「对这批 kind 有导入权限」的角色：无角色/跨种类 403 且不返回行数据。"""
    batch = _batch(session, event)
    denied = client.get(f"/api/imports/{batch.id}", headers=hdrs(None))
    assert denied.status_code == 403, denied.text
    assert "rows" not in denied.text and "payload" not in denied.text

    cross = client.get(f"/api/imports/{batch.id}", headers=hdrs("biz_editor"))
    assert cross.status_code == 403, cross.text  # 名单批次，商务编辑不能读

    ok = client.get(f"/api/imports/{batch.id}", headers=hdrs("ops_editor"))
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["batch_id"] == str(batch.id) and body["kind"] == "roster"
    assert body["rows"] and all("payload" not in row for row in body["rows"])

    coop_batch = _batch(session, event, kind=importer.COOPERATION)
    assert client.get(f"/api/imports/{coop_batch.id}",
                      headers=hdrs("ops_editor")).status_code == 403
    assert client.get(f"/api/imports/{coop_batch.id}",
                      headers=hdrs("biz_editor")).status_code == 200


# ---------------------------------------------------------------- 管理类接口不再随服务暴露
def test_admin_routes_not_exposed(client, session, event):
    """演练数据与恢复演练只留命令行入口（scripts/seed_drills.py、scripts/restore_drill.py）。"""
    assert not [r for r in app.routes if "/admin" in getattr(r, "path", "")]
    for path in ("/api/admin/seed", "/api/admin/restore-drill"):
        resp = client.post(path, headers=hdrs("ops_editor"))
        assert resp.status_code in (404, 405), (path, resp.status_code)
