"""标签审核领域服务。

审核流程：草稿→待受理→已受理→已确认→（可退回重办→待重办→重新提交→待受理），
印签凭据核销开印后标签进入已印出。审核授权（谁在什么时段、瓶型、批次内能办）
统一走 sign_auth；已印出标签永久保留当时的批准人和授权，不随换班改写。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.clock import format_time, now, parse_time
from app.services.sign_auth import can_handle, filling_spec
from app.store import store

CERT_MODULE = "print_certificate"


class LabelDesignService(BaseModuleService):
    MODULE = "label_design"
    ENTITY = "标签方案"
    OPERATION_TERM = "审核标签"
    LIST_FIELDS = [
        "产品名称", "瓶型规格", "配料表", "营养成分", "追溯条码", "关联灌装批次",
        "受理审核人", "批准审核人", "批准授权", "印签编号", "登记编号", "负责人",
        "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["产品名称", "配料表", "营养成分", "关联灌装批次"]
    STATUS_ORDER = ["草稿", "待受理", "已受理", "已确认", "待重办", "已印出", "已撤回"]
    ACTION_RULES = {
        "提交确认": "待受理",
        "受理标签": "已受理",
        "审核标签": "已确认",
        "下发印签": "已确认",
        "退回重办": "待重办",
        "重新提交": "待受理",
        "撤回记录": "已撤回",
    }
    NEGATIVE_ACTIONS = ["退回重办", "撤回记录"]

    # 还在审核流程内、授权人可办的状态
    OPEN_STATUSES = ("待受理", "已受理")
    # 已经实际印出或撤回的记录不可再改
    LOCKED_STATUSES = ("已印出", "已撤回")

    def _next_cert_id(self) -> int:
        return max((int(row.get("id", 0)) for row in store.rows(CERT_MODULE)), default=0) + 1

    def _seal_exists(self, seal_no: str) -> bool:
        # 印签编号全局唯一：一旦登记（含已作废、已核销）就不能再次下发，
        # 从源头保证同一印签编号最多核销一次。
        return any(
            str(row.get("印签编号", "")) == seal_no
            for row in store.rows(CERT_MODULE)
        )

    def _open_cert(self, label_id: int) -> dict[str, Any] | None:
        for row in store.rows(CERT_MODULE):
            if int(row.get("关联标签方案", 0)) == label_id and row.get("status") == "可领用":
                return row
        return None

    def validate_create(self, values: dict[str, Any]) -> tuple[bool, str]:
        fill_id = values.get("关联灌装批次")
        try:
            fid = int(fill_id)
        except (ValueError, TypeError):
            return False, f"关联灌装批次 ID 无效：{fill_id}"
        if not store.exists("filling_line", fid):
            return False, f"关联灌装批次 {fid} 不存在或已被撤回"
        spec = str(values.get("瓶型规格", "")).strip()
        actual = filling_spec(fid)
        if spec and actual and spec not in actual and actual not in spec:
            return False, f"标签瓶型「{spec}」与灌装批次 {fid} 的瓶型「{actual}」不一致"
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
            entry[field] = values.get(field)
        fid = int(values["关联灌装批次"])
        if not entry.get("瓶型规格"):
            entry["瓶型规格"] = filling_spec(fid)
        entry["关联灌装批次"] = fid
        entry["受理时间"] = ""
        entry["批准时间"] = ""
        entry["批准历史"] = []
        entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = True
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
        if entry.get("status") in self.LOCKED_STATUSES:
            return None, f"标签方案已{entry.get('status')}，批准人和授权已封存，不能再执行{action}"

        moment = parse_time(at) or now()
        values = values or {}

        if action == "提交确认":
            if entry.get("status") != "草稿":
                return None, f"草稿状态的标签才能提交，当前为「{entry.get('status')}」"
            entry["status"] = "待受理"
            entry["pending"] = True
            return entry, "标签方案已提交，等待授权审核人受理"

        if action == "受理标签":
            if entry.get("status") not in self.OPEN_STATUSES:
                return None, f"待受理/已受理的标签才能受理，当前为「{entry.get('status')}」"
            ok, msg = can_handle(entry, operator, moment)
            if not ok:
                return None, msg
            entry["受理审核人"] = operator
            entry["受理时间"] = format_time(moment)
            entry["status"] = "已受理"
            entry["pending"] = True
            return entry, f"{operator} 已在授权时段内受理该标签方案"

        if action == "审核标签":
            if entry.get("status") not in self.OPEN_STATUSES:
                return None, f"待受理/已受理的标签才能审核批准，当前为「{entry.get('status')}」"
            ok, msg = can_handle(entry, operator, moment)
            if not ok:
                return None, msg
            fill = store.find("filling_line", int(entry["关联灌装批次"]))
            if fill is None or fill.get("status") != "已确认":
                return None, (
                    f"关联灌装批次 {entry.get('关联灌装批次')} 未确认，"
                    "请先确认灌装批次后再审核标签"
                )
            if not entry.get("受理审核人"):
                entry["受理审核人"] = operator
                entry["受理时间"] = format_time(moment)
            history = list(entry.get("批准历史") or [])
            history.append(
                f"{format_time(moment)} 由{operator}批准（瓶型{entry.get('瓶型规格')}、"
                f"灌装批次{entry.get('关联灌装批次')}）"
            )
            entry["批准历史"] = history
            entry["批准审核人"] = operator
            entry["批准时间"] = format_time(moment)
            entry["批准授权"] = (
                f"{operator} 授权时段内批准｜瓶型{entry.get('瓶型规格')}｜"
                f"批次{entry.get('关联灌装批次')}"
            )
            entry["status"] = "已确认"
            entry["pending"] = False
            return entry, f"标签方案已由{operator}审核通过，可下发印签凭据"

        if action == "下发印签":
            if entry.get("status") != "已确认":
                return None, f"已确认的标签才能下发印签，当前为「{entry.get('status')}」"
            if self._open_cert(entry_id):
                return None, "该标签已有可领用的印签凭据，印签未核销前不能重复下发"
            seal_no = str(values.get("印签编号", "")).strip()
            if not seal_no:
                return None, "下发印签必须填写印签编号"
            if self._seal_exists(seal_no):
                return None, f"印签编号 {seal_no} 已登记，同一印签编号最多核销一次，不能重复领用"
            cert = {
                "id": self._next_cert_id(),
                "印签编号": seal_no,
                "瓶型规格": entry.get("瓶型规格", ""),
                "关联标签方案": entry_id,
                "关联灌装批次": entry.get("关联灌装批次"),
                "批准审核人": entry.get("批准审核人", ""),
                "下发时间": format_time(moment),
                "开印时间": "",
                "开印核对人": "",
                "登记编号": f"SEAL-{seal_no}",
                "备注说明": f"标签方案{entry_id}审核通过后下发",
                "status": "可领用",
                "pending": True,
                "abnormal": False,
            }
            store.rows(CERT_MODULE).append(cert)
            entry["印签编号"] = seal_no
            return cert, f"印签凭据 {seal_no} 已下发，灌装核对签印归属后可核销开印"

        if action == "退回重办":
            if entry.get("status") != "已确认":
                return None, f"已确认的标签才能退回重办，当前为「{entry.get('status')}」"
            open_cert = self._open_cert(entry_id)
            if open_cert:
                open_cert["status"] = "已作废"
                open_cert["pending"] = False
                open_cert["abnormal"] = True
                open_cert["备注说明"] = (
                    str(open_cert.get("备注说明", "")) + f"｜{format_time(moment)} 标签退回重办，凭据作废"
                )
            entry["印签编号"] = ""
            entry["受理审核人"] = ""
            entry["受理时间"] = ""
            entry["批准审核人"] = ""
            entry["批准时间"] = ""
            entry["批准授权"] = ""
            entry["status"] = "待重办"
            entry["pending"] = True
            entry["abnormal"] = True
            return entry, "标签方案已退回标签审核，未核销的印签凭据同步作废，可重新提交"

        if action == "重新提交":
            if entry.get("status") != "待重办":
                return None, f"待重办的标签才能重新提交，当前为「{entry.get('status')}」"
            entry["status"] = "待受理"
            entry["pending"] = True
            entry["abnormal"] = False
            return entry, "标签方案已重新提交，进入待签队列，可再次受理和批准"

        if action == "撤回记录":
            entry["status"] = "已撤回"
            entry["pending"] = False
            entry["abnormal"] = True
            return entry, "标签方案已撤回"

        return None, f"动作「{action}」暂未实现"
