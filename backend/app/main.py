"""FastAPI 服务：导入预览/确认/重试（含角色控制）、名单导出。

演练数据与备份恢复演练**只提供命令行入口**，不随服务暴露：
``python -m scripts.seed_drills`` / ``python -m scripts.restore_drill``。

启动：uvicorn app.main:app --reload（DATABASE_URL 由环境变量提供）
"""
from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import exporter, importer
from .db import get_db
from .models import ImportBatch, ImportRow

app = FastAPI(title="EVT-10 线下活动管理系统 · 数据模型与导入导出", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def actor_of(request: Request) -> tuple[str, set[str]]:
    """身份与角色只从请求头读取；不带 X-Roles 视为「无任何角色」，导出与导入都会被拒绝。

    调用方（桌面端管理页）自己带 ``X-Actor`` / ``X-Roles``；EVT-09 鉴权组件接入后，
    这里换成从会话/令牌解析角色，接口签名不变。
    """
    actor = request.headers.get("X-Actor", "anonymous")
    roles = {r.strip() for r in request.headers.get("X-Roles", "").split(",") if r.strip()}
    return actor, roles


# EVT-09 鉴权桩的进程内实例：导入（按 kind 分角色）与导出共用。
AUTHZ = exporter.AuthzStub()


def _require_import_role(kind: str, roles: set[str]) -> None:
    """按导入种类判角色：名单要运营编辑，合作记录要商务编辑。

    403 时直接返回，不建批次、不写任何表（连审计都不写，避免「被拒请求留下痕迹」
    被误读成导入已经发生）。
    """
    if AUTHZ.can_import(kind, roles):
        return
    required = AUTHZ.required_import_role(kind) or "运营编辑/商务编辑"
    raise HTTPException(
        403, f"无导入权限：{kind} 导入需要 {required} 角色（EVT-09 授权）"
    )


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "service": "evt-10"}


@app.post("/api/events/{event_id}/imports/{kind}/preview")
async def preview_import(event_id: uuid.UUID, kind: str, request: Request,
                         filename: str = Query("upload.csv"),
                         db: Session = Depends(get_db)) -> dict:
    if kind not in (importer.ROSTER, importer.COOPERATION):
        raise HTTPException(400, "kind 只能是 roster 或 cooperation")
    actor, roles = actor_of(request)
    # 先判权限再读文件：被拒的请求不建批次、不落任何行。
    _require_import_role(kind, roles)
    raw = await request.body()
    if not raw:
        raise HTTPException(400, "文件为空")
    try:
        batch = importer.preview(db, kind, event_id, filename, raw, actor=actor)
    except importer.ImportParseError as exc:
        raise HTTPException(400, str(exc)) from exc
    db.commit()
    rows = list(db.scalars(select(ImportRow).where(ImportRow.batch_id == batch.id)
                           .order_by(ImportRow.line_no)))
    return {
        "batch_id": str(batch.id),
        "kind": batch.kind,
        "status": batch.status,
        "counts": {"rows": batch.row_count, "new": batch.new_count,
                   "update": batch.update_count, "duplicate": batch.duplicate_count,
                   "error": batch.error_count},
        "rows": [{"line_no": r.line_no, "action": r.action, "message": r.message,
                  "status": r.status, "payload": r.payload} for r in rows],
    }


@app.post("/api/imports/{batch_id}/confirm")
def confirm_import(batch_id: uuid.UUID, request: Request, db: Session = Depends(get_db)) -> dict:
    actor, roles = actor_of(request)
    batch = db.get(ImportBatch, batch_id)
    if batch is None:
        raise HTTPException(404, "批次不存在")
    # 批次里带着 kind，确认导入沿用同一套角色判断（合作批次要商务编辑）。
    _require_import_role(batch.kind, roles)
    summary = importer.apply_batch(db, batch, actor=actor)
    db.commit()
    return {"counts": {"new": batch.new_count, "update": batch.update_count},
            "result": summary}


class Correction(BaseModel):
    line_no: int
    name: str | None = None
    phone: str | None = None
    email: str | None = None
    roles: list[str] | None = None
    registration_status: str | None = None
    org_name: str | None = None
    stage: str | None = None
    benefit_code: str | None = None
    benefit_quantity: int | None = None


class RetryBody(BaseModel):
    rows: list[Correction] = Field(default_factory=list)


@app.post("/api/imports/{batch_id}/retry")
def retry_import(batch_id: uuid.UUID, body: RetryBody, request: Request,
                 db: Session = Depends(get_db)) -> dict:
    actor, roles = actor_of(request)
    batch = db.get(ImportBatch, batch_id)
    if batch is None:
        raise HTTPException(404, "批次不存在")
    # 重试也要按「这个批次是哪种导入」判权限，不能靠调用方自报 kind。
    _require_import_role(batch.kind, roles)
    corrections = [c.model_dump(exclude_none=True) for c in body.rows]
    summary = importer.retry_failed(db, batch, corrections, actor=actor)
    db.commit()
    return {"result": summary}


@app.get("/api/imports/{batch_id}")
def get_batch(batch_id: uuid.UUID, request: Request, db: Session = Depends(get_db)) -> dict:
    _actor, roles = actor_of(request)
    batch = db.get(ImportBatch, batch_id)
    if batch is None:
        raise HTTPException(404, "批次不存在")
    # 读批次沿用同一套角色判断（按批次 kind）：无权限 403，且响应里不带任何行数据。
    _require_import_role(batch.kind, roles)
    rows = list(db.scalars(select(ImportRow).where(ImportRow.batch_id == batch.id)
                           .order_by(ImportRow.line_no)))
    return {
        "batch_id": str(batch.id), "kind": batch.kind, "status": batch.status,
        "counts": {"new": batch.new_count, "update": batch.update_count,
                   "duplicate": batch.duplicate_count, "error": batch.error_count},
        "rows": [{"line_no": r.line_no, "action": r.action, "status": r.status,
                  "message": r.message, "target_id": str(r.target_id) if r.target_id else None}
                 for r in rows],
    }


@app.get("/api/events/{event_id}/exports/roster")
def export_roster(event_id: uuid.UUID, request: Request, fmt: str = "csv",
                  status: str | None = None, role: str | None = None,
                  db: Session = Depends(get_db)) -> Response:
    actor, roles = actor_of(request)
    try:
        payload, meta = exporter.export_roster(db, event_id=event_id, actor=actor, roles=roles,
                                               fmt=fmt, status=status, role=role)
    except exporter.ExportDenied as exc:
        raise HTTPException(403, str(exc)) from exc
    media = ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
             if fmt.lower() == "xlsx" else "text/csv; charset=utf-8")
    return Response(content=payload, media_type=media, headers={
        "Content-Disposition": f'attachment; filename="roster-{event_id}.{fmt}"',
        "X-Export-Id": meta["export_id"],
        "X-Export-Masked": str(meta["masked"]).lower(),
        "X-Export-Rows": str(meta["rows"]),
    })


# 桌面端管理页：frontend 构建产物存在时由同一个服务托管（/api/* 仍走上面的接口）。
# 前端单独部署时不需要这段，直接 npm run dev / 静态托管 dist 即可。
_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if _DIST.is_dir():
    from fastapi.staticfiles import StaticFiles

    app.mount("/", StaticFiles(directory=str(_DIST), html=True), name="console")
