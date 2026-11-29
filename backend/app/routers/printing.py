"""印签授权专用路由：审核人待签收件箱等不适合通用资源路径的查询。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.schemas import PageResult
from app.services.sign_auth import pending_labels_for

router = APIRouter(prefix="/api/label_design", tags=["印签授权"])


@router.get("/pending/inbox", response_model=PageResult[dict])
def pending_inbox(
    operator: str = Query(..., description="当前值班审核人"),
    at: str | None = Query(default=None, description="可选：按指定时刻计算授权，便于追溯重叠时段"),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=50, ge=1, le=200),
) -> PageResult[dict]:
    """只返回该审核人在授权时段、瓶型规格和负责批次内能办的待签方案。"""
    operator = operator.strip()
    if not operator:
        raise HTTPException(status_code=400, detail="缺少审核人信息，请先选择当前值班审核人")
    items = pending_labels_for(operator, at)
    total = len(items)
    start = (page - 1) * size
    return PageResult(items=items[start:start + size], total=total, page=page, size=size)
