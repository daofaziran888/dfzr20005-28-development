"""替班签印授权共享领域逻辑：按审核人、授权时段、瓶型规格和负责批次判定可办范围。

标签审核、待签收件箱和印签凭据都通过这里判断权限，保证三处口径一致：
- 审核人只能看到自己在授权时段、瓶型规格和负责批次内能办的待签方案；
- 原审核人走自己的授权窗口，替班审核人走替版授权窗口；
- 替班授权按瓶型和批次收敛，例如 250g 的替班权限不能用于 500g 方案。
"""
from __future__ import annotations

from typing import Any

from app.services.clock import now, parse_time
from app.store import store

DELEGATION_MODULE = "sign_delegation"
LABEL_MODULE = "label_design"
FILLING_MODULE = "filling_line"
# 还在审核流程内、可以被授权人受理/批准的标签状态
PENDING_LABEL_STATUSES = ("待受理", "已受理")


def parse_batches(value: Any) -> list[int]:
    """负责批次支持前端传入列表或逗号分隔字符串，统一成整数批次 ID 列表。"""
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        raw_items = list(value)
    else:
        raw_items = str(value).replace("，", ",").split(",")
    batches: list[int] = []
    for item in raw_items:
        text = str(item).strip()
        if not text:
            continue
        try:
            batch_id = int(text)
        except (TypeError, ValueError):
            continue
        if batch_id not in batches:
            batches.append(batch_id)
    return batches


def filling_spec(fill_id: Any) -> str:
    """读取灌装批次的瓶型规格；批次不存在时返回空串。"""
    try:
        fid = int(fill_id)
    except (TypeError, ValueError):
        return ""
    fill = store.find(FILLING_MODULE, fid)
    return str(fill.get("瓶型规格", "")) if fill else ""


def active_windows(operator: str, at: Any = None) -> list[dict[str, Any]]:
    """返回某审核人在指定时刻处于生效状态、且时段覆盖该时刻的全部授权窗口。"""
    moment = parse_time(at) or now()
    windows: list[dict[str, Any]] = []
    for row in store.rows(DELEGATION_MODULE):
        if row.get("status") != "生效中":
            continue
        start = parse_time(row.get("授权开始"))
        end = parse_time(row.get("授权结束"))
        if start is None or end is None or not (start <= moment <= end):
            continue
        original = str(row.get("原审核人", "")).strip()
        substitute = str(row.get("替班审核人", "")).strip()
        # 原审核人只走自己的授权窗口（未登记替班人的窗口）；
        # 替班审核人只能走把他本人登记为替班审核人的窗口，不能借原审核人窗口行权。
        if substitute:
            if operator != substitute:
                continue
        elif operator != original:
            continue
        windows.append(row)
    return windows


def can_handle(label: dict[str, Any], operator: str, at: Any = None) -> tuple[bool, str]:
    """判断审核人能否在指定时刻受理/批准该标签方案。"""
    if not operator:
        return False, "缺少审核人信息，请先选择当前值班审核人"
    if label.get("status") not in PENDING_LABEL_STATUSES:
        return False, f"标签方案当前为「{label.get('status')}」，不在可审核流程内"
    fill_id = label.get("关联灌装批次")
    spec = str(label.get("瓶型规格", "")).strip() or filling_spec(fill_id)
    windows = active_windows(operator, at)
    if not windows:
        return False, f"审核人{operator}在当前时段没有生效的签印授权"
    for window in windows:
        if str(window.get("瓶型规格", "")).strip() != spec:
            continue
        batches = parse_batches(window.get("负责批次"))
        try:
            label_batch = int(fill_id)
        except (TypeError, ValueError):
            label_batch = -1
        if label_batch in batches:
            return True, ""
    return False, (
        f"审核人{operator}的授权不覆盖{spec}瓶型、灌装批次{fill_id}，"
        "替班签印授权不能跨瓶型或跨批次办理"
    )


def pending_labels_for(operator: str, at: Any = None) -> list[dict[str, Any]]:
    """审核人在指定时刻能看到的全部待签方案（仅自己授权时段和规格内）。"""
    moment = parse_time(at) or now()
    visible: list[dict[str, Any]] = []
    for label in store.rows(LABEL_MODULE):
        if label.get("status") not in PENDING_LABEL_STATUSES:
            continue
        ok, _ = can_handle(label, operator, moment)
        if ok:
            visible.append(label)
    return visible
