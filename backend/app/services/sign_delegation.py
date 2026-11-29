"""替班签印授权领域服务：按班次、瓶型规格和负责批次登记原审核人与替班审核人的授权时段。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.clock import parse_time
from app.services.sign_auth import filling_spec, parse_batches
from app.store import store


class SignDelegationService(BaseModuleService):
    MODULE = "sign_delegation"
    ENTITY = "替班签印授权"
    OPERATION_TERM = "停用授权"
    LIST_FIELDS = [
        "班次", "瓶型规格", "负责批次", "原审核人", "替班审核人",
        "授权开始", "授权结束", "登记编号", "备注说明",
    ]
    REQUIRED_FIELDS = ["班次", "瓶型规格", "负责批次", "原审核人", "授权开始", "授权结束"]
    STATUS_ORDER = ["生效中", "已停用"]
    ACTION_RULES = {"停用授权": "已停用"}
    NEGATIVE_ACTIONS = ["停用授权"]

    def validate_create(self, values: dict[str, Any]) -> tuple[bool, str]:
        start = parse_time(values.get("授权开始"))
        end = parse_time(values.get("授权结束"))
        if start is None or end is None:
            return False, "授权开始/结束时间格式应为 YYYY-MM-DD HH:MM"
        if start >= end:
            return False, "授权开始时间必须早于授权结束时间"

        original = str(values.get("原审核人", "")).strip()
        substitute = str(values.get("替班审核人", "")).strip()
        if substitute and substitute == original:
            return False, "替班审核人不能与原审核人为同一人"

        spec = str(values.get("瓶型规格", "")).strip()
        for batch_id in parse_batches(values.get("负责批次")):
            if not store.exists("filling_line", batch_id):
                return False, f"负责批次 {batch_id} 不存在或已被撤回"
            actual = filling_spec(batch_id)
            if actual and spec and spec not in actual and actual not in spec:
                return False, (
                    f"灌装批次 {batch_id} 的瓶型规格为「{actual}」，"
                    f"与授权瓶型「{spec}」不一致，替班授权不能跨瓶型登记"
                )
        return True, ""

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing
        ok, msg = self.validate_create(values)
        if not ok:
            return None, [msg]

        rows = store.rows(self.MODULE)
        entry: dict[str, Any] = {
            "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
        }
        for field in self.LIST_FIELDS:
            if field == "负责批次":
                entry[field] = parse_batches(values.get(field))
            else:
                entry[field] = values.get(field)
        entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = False
        entry["abnormal"] = False
        rows.append(entry)
        return entry, []

    def run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
        operator: str = "",
        at: Any = None,
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        entry["status"] = target
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"
