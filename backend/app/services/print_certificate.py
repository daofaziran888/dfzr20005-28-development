"""印签凭据领域服务。

凭据由标签审核「下发印签」动作生成，灌装产线核对签印归属后执行「核销开印」：
- 同一印签编号在全表唯一，已核销凭据不能再次领用或再次核销；
- 核销时必须确认对应标签已审核通过、灌装批次已确认；
- 实际开印后标签进入「已印出」，批准人和当时授权永久保留，不随换班改写。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.clock import format_time, now, parse_time
from app.store import store

LABEL_MODULE = "label_design"


class PrintCertificateService(BaseModuleService):
    MODULE = "print_certificate"
    ENTITY = "印签凭据"
    OPERATION_TERM = "核销开印"
    LIST_FIELDS = [
        "印签编号", "瓶型规格", "关联标签方案", "关联灌装批次", "批准审核人",
        "下发时间", "开印时间", "开印核对人", "登记编号", "备注说明",
    ]
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER = ["可领用", "已核销", "已作废"]
    ACTION_RULES = {"核销开印": "已核销", "作废凭据": "已作废"}
    NEGATIVE_ACTIONS = ["作废凭据"]

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        # 印签凭据只能由标签审核流程下发，避免绕过审核直接开印
        return None, ["印签凭据不允许手工登记，请在标签审核中对已确认方案执行「下发印签」"]

    def run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
        operator: str = "",
        at: Any = None,
    ) -> tuple[dict[str, Any] | None, str]:
        cert = store.find(self.MODULE, entry_id)
        if cert is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        moment = parse_time(at) or now()
        values = values or {}

        if action == "核销开印":
            if cert.get("status") == "已核销":
                return None, (
                    f"印签编号 {cert.get('印签编号')} 已核销开印，"
                    "同一印签编号最多核销一次，不能重复领用"
                )
            if cert.get("status") == "已作废":
                return None, f"印签编号 {cert.get('印签编号')} 已作废，不能开印"
            label = store.find(LABEL_MODULE, int(cert.get("关联标签方案", 0)))
            if label is None:
                return None, "关联标签方案不存在，无法核对签印归属"
            if label.get("status") != "已确认":
                return None, (
                    f"关联标签方案当前为「{label.get('status')}」，"
                    "只有已审核通过的标签才能开印"
                )
            if str(label.get("印签编号", "")) != str(cert.get("印签编号", "")):
                return None, (
                    f"凭据印签 {cert.get('印签编号')} 与标签当前印签 "
                    f"{label.get('印签编号')} 不一致，请重新核对签印归属"
                )
            fill = store.find("filling_line", int(cert.get("关联灌装批次", 0)))
            if fill is None or fill.get("status") != "已确认":
                return None, "关联灌装批次未确认，灌装核对未通过，不能实际开印"

            cert["status"] = "已核销"
            cert["pending"] = False
            cert["开印时间"] = format_time(moment)
            cert["开印核对人"] = operator or "灌装核对"
            # 实际印出后封存标签：批准人与当时授权保留，换班不自动改写
            label["status"] = "已印出"
            label["pending"] = False
            label["开印时间"] = cert["开印时间"]
            label["开印核对人"] = cert["开印核对人"]
            return cert, (
                f"印签 {cert.get('印签编号')} 已由{cert['开印核对人']}核销，"
                f"{cert.get('瓶型规格')}标签正式开印；批准人{label.get('批准审核人')}已封存"
            )

        if action == "作废凭据":
            if cert.get("status") != "可领用":
                return None, f"仅可领用状态的凭据可以作废，当前为「{cert.get('status')}」"
            cert["status"] = "已作废"
            cert["pending"] = False
            cert["abnormal"] = True
            cert["备注说明"] = (
                str(cert.get("备注说明", "")) + f"｜{format_time(moment)} 手工作废"
            )
            label = store.find(LABEL_MODULE, int(cert.get("关联标签方案", 0)))
            if label is not None and str(label.get("印签编号", "")) == str(cert.get("印签编号", "")):
                label["印签编号"] = ""
            return cert, f"印签凭据 {cert.get('印签编号')} 已作废"

        return None, f"动作「{action}」暂未实现"
