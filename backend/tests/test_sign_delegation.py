"""夜间替班签印授权端到端测试。

场景设定（种子数据）：
- 标签 3、4：250g 圆肩玻璃瓶，灌装批次 3、4，两份审批同时办理；
- 标签 5：500g 六角玻璃瓶，灌装批次 5，仅原审核人「标签审核-陈工」负责；
- 临时审核「临时审核-周敏」19:55 起有 250g 替班授权，原审核回执 20:00 才可用，
  20:00-20:05 为五分钟重叠授权时段；
- 替班授权只覆盖 250g 批次 3、4，不能办理 500g 方案。
"""
from __future__ import annotations

import pytest

from app.services import service_for
from app.services.sign_auth import pending_labels_for
from app.store import store

ORIG = "标签审核-陈工"
TEMP = "临时审核-周敏"
BEFORE_OVERLAP = "2026-11-29 19:57:00"   # 仅临时审核有授权
OVERLAP = "2026-11-29 20:03:00"          # 五分钟重叠，两人都有授权
AFTER_TEMP = "2026-11-29 21:30:00"       # 仅原审核有授权


@pytest.fixture(autouse=True)
def reset_flow():
    """每个用例前把夜班标签和凭据恢复成初始待办状态。"""
    for label_id in (3, 4, 5):
        label = store.find("label_design", label_id)
        label["status"] = "待受理"
        label["pending"] = True
        label["abnormal"] = False
        label["受理审核人"] = label["受理时间"] = ""
        label["批准审核人"] = label["批准时间"] = label["批准授权"] = ""
        label["印签编号"] = label["开印时间"] = label["开印核对人"] = ""
        label["批准历史"] = []
    # 清掉测试过程中新增的印签凭据，只保留种子里的 1、2
    certs = store.rows("print_certificate")
    for cert in list(certs):
        if int(cert["id"]) > 2:
            certs.remove(cert)
    yield


class TestDelegationAuthorization:
    """替班授权窗口与可见范围。"""

    def test_temp_starts_earlier_original_receipt_later(self):
        label3 = store.find("label_design", 3)
        svc = service_for("label_design")

        # 19:57 原审核回执尚不可用，不能受理
        entry, msg = svc.run_action(3, "受理标签", operator=ORIG, at=BEFORE_OVERLAP)
        assert entry is None and "没有生效的签印授权" in msg
        # 临时审核先开始，可以先受理
        entry, msg = svc.run_action(3, "受理标签", operator=TEMP, at=BEFORE_OVERLAP)
        assert entry is not None and entry["受理审核人"] == TEMP

    def test_overlap_window_both_authorized_for_250g(self):
        assert {r["id"] for r in pending_labels_for(TEMP, OVERLAP)} == {3, 4}
        assert {r["id"] for r in pending_labels_for(ORIG, OVERLAP)} == {3, 4, 5}

    def test_substitute_cannot_handle_500g(self):
        svc = service_for("label_design")
        entry, msg = svc.run_action(5, "受理标签", operator=TEMP, at=OVERLAP)
        assert entry is None and "500g" in msg
        entry, msg = svc.run_action(5, "审核标签", operator=TEMP, at=OVERLAP)
        assert entry is None

    def test_temp_window_expires_original_continues(self):
        # 21:30 临时授权（至21:00）已结束
        assert pending_labels_for(TEMP, AFTER_TEMP) == []
        assert {r["id"] for r in pending_labels_for(ORIG, AFTER_TEMP)} == {3, 4, 5}

    def test_inbox_only_returns_pending_flow_labels(self):
        # 已印出的历史标签不在任何待签收件箱里
        ids = {r["id"] for r in pending_labels_for(ORIG, OVERLAP)}
        assert 1 not in ids and 2 not in ids

    def test_delegation_rejects_cross_spec_batches(self):
        svc = service_for("sign_delegation")
        entry, missing = svc.create_entry({
            "班次": "夜班", "瓶型规格": "250g圆肩玻璃瓶", "负责批次": [5],
            "原审核人": ORIG, "替班审核人": TEMP,
            "授权开始": "2026-11-29 19:00:00", "授权结束": "2026-11-29 22:00:00",
        })
        assert entry is None and "瓶型" in missing[0]

    def test_delegation_validates_time_range(self):
        svc = service_for("sign_delegation")
        entry, missing = svc.create_entry({
            "班次": "夜班", "瓶型规格": "250g圆肩玻璃瓶", "负责批次": [3],
            "原审核人": ORIG,
            "授权开始": "2026-11-29 22:00:00", "授权结束": "2026-11-29 21:00:00",
        })
        assert entry is None and "早于" in missing[0]


class TestApprovalOrderVariants:
    """同一 250g 标签两份审批同时办理，受理/批准顺序不同的两种情况。"""

    def test_temp_accepts_temp_approves_preserves_temp_as_approver(self):
        svc = service_for("label_design")
        svc.run_action(3, "受理标签", operator=TEMP, at=BEFORE_OVERLAP)
        entry, msg = svc.run_action(3, "审核标签", operator=TEMP, at=OVERLAP)
        assert entry is not None and entry["status"] == "已确认"
        assert entry["批准审核人"] == TEMP
        assert entry["批准授权"].startswith(TEMP)
        assert len(entry["批准历史"]) == 1 and TEMP in entry["批准历史"][0]

    def test_original_accepts_and_approves_first(self):
        svc = service_for("label_design")
        entry, _ = svc.run_action(4, "受理标签", operator=ORIG, at=OVERLAP)
        assert entry["受理审核人"] == ORIG
        entry, _ = svc.run_action(4, "审核标签", operator=ORIG, at=OVERLAP)
        assert entry["批准审核人"] == ORIG
        assert entry["status"] == "已确认"

    def test_500g_only_original_approves_and_can_open_print(self):
        label_svc = service_for("label_design")
        cert_svc = service_for("print_certificate")
        label_svc.run_action(5, "受理标签", operator=ORIG, at=AFTER_TEMP)
        entry, _ = label_svc.run_action(5, "审核标签", operator=ORIG, at=AFTER_TEMP)
        assert entry["批准审核人"] == ORIG
        entry, msg = label_svc.run_action(
            5, "下发印签", values={"印签编号": "SEAL-500-NEW"}, operator=ORIG, at=AFTER_TEMP)
        assert entry is not None and entry["status"] == "可领用"
        cert_id = entry["id"]
        entry, msg = cert_svc.run_action(cert_id, "核销开印", operator="产线长-周工", at=AFTER_TEMP)
        assert entry["status"] == "已核销"
        assert store.find("label_design", 5)["status"] == "已印出"


class TestSealCertificateLifecycle:
    """印签凭据下发、核销、重复领用与退回重办。"""

    def _approve(self, label_id: int, seal_no: str, operator: str = ORIG, at: str = OVERLAP):
        svc = service_for("label_design")
        svc.run_action(label_id, "受理标签", operator=operator, at=at)
        svc.run_action(label_id, "审核标签", operator=operator, at=at)
        cert, msg = svc.run_action(
            label_id, "下发印签", values={"印签编号": seal_no}, operator=operator, at=at)
        assert cert is not None, msg
        return cert

    def test_seal_number_can_only_be_redeemed_once(self):
        cert = self._approve(3, "SEAL-250-A")
        cert_svc = service_for("print_certificate")
        entry, _ = cert_svc.run_action(cert["id"], "核销开印", operator="产线长-周工", at=OVERLAP)
        assert entry["status"] == "已核销"
        # 再次核销必须被拒
        entry, msg = cert_svc.run_action(cert["id"], "核销开印", operator="产线长-周工", at=OVERLAP)
        assert entry is None and "最多核销一次" in msg

    def test_seal_number_unique_across_labels(self):
        self._approve(3, "SEAL-DUP")
        svc = service_for("label_design")
        svc.run_action(4, "受理标签", operator=ORIG, at=OVERLAP)
        svc.run_action(4, "审核标签", operator=ORIG, at=OVERLAP)
        entry, msg = svc.run_action(
            4, "下发印签", values={"印签编号": "SEAL-DUP"}, operator=ORIG, at=OVERLAP)
        assert entry is None and "SEAL-DUP" in msg

    def test_cannot_issue_two_open_certs_for_one_label(self):
        svc = service_for("label_design")
        self._approve(3, "SEAL-250-X")
        entry, msg = svc.run_action(
            3, "下发印签", values={"印签编号": "SEAL-250-Y"}, operator=ORIG, at=OVERLAP)
        assert entry is None and "重复下发" in msg

    def test_printed_label_keeps_approver_and_locks(self):
        cert = self._approve(3, "SEAL-250-LOCK", operator=TEMP, at=OVERLAP)
        cert_svc = service_for("print_certificate")
        cert_svc.run_action(cert["id"], "核销开印", operator="产线长-周工", at=OVERLAP)
        label = store.find("label_design", 3)
        assert label["status"] == "已印出" and label["批准审核人"] == TEMP
        svc = service_for("label_design")
        # 换班后原审核不能改写已印出标签的批准人
        entry, msg = svc.run_action(3, "退回重办", operator=ORIG, at=AFTER_TEMP)
        assert entry is None and "封存" in msg
        assert store.find("label_design", 3)["批准审核人"] == TEMP

    def test_return_for_redo_voids_cert_and_allows_resubmit(self):
        cert = self._approve(4, "SEAL-250-REDO")
        svc = service_for("label_design")
        entry, msg = svc.run_action(4, "退回重办", operator=ORIG, at=OVERLAP)
        assert entry["status"] == "待重办" and entry["批准审核人"] == ""
        # 历史批准轨迹仍保留，已批准与待重办可区分
        assert len(entry["批准历史"]) == 1
        voided = store.find("print_certificate", cert["id"])
        assert voided["status"] == "已作废"
        # 未办成的方案回到标签审核后可再次提交并重新批准
        entry, _ = svc.run_action(4, "重新提交", operator=ORIG, at=AFTER_TEMP)
        assert entry["status"] == "待受理"
        entry, _ = svc.run_action(4, "受理标签", operator=ORIG, at=AFTER_TEMP)
        entry, _ = svc.run_action(4, "审核标签", operator=ORIG, at=AFTER_TEMP)
        assert entry["status"] == "已确认" and entry["批准审核人"] == ORIG
        # 作废编号不能再次领用，需要新编号
        entry, msg = svc.run_action(
            4, "下发印签", values={"印签编号": "SEAL-250-REDO"}, operator=ORIG, at=AFTER_TEMP)
        assert entry is None and "最多核销一次" in msg
        entry, msg = svc.run_action(
            4, "下发印签", values={"印签编号": "SEAL-250-REDO-2"}, operator=ORIG, at=AFTER_TEMP)
        assert entry is not None and entry["status"] == "可领用"

    def test_open_print_requires_confirmed_filling_batch(self):
        svc = service_for("label_design")
        cert_svc = service_for("print_certificate")
        cert = self._approve(3, "SEAL-250-FILL")
        fill = store.find("filling_line", 3)
        fill["status"] = "待确认"
        try:
            entry, msg = cert_svc.run_action(cert["id"], "核销开印", operator="产线长-周工", at=OVERLAP)
            assert entry is None and "灌装批次未确认" in msg
            assert store.find("print_certificate", cert["id"])["status"] == "可领用"
        finally:
            fill["status"] = "已确认"

    def test_certificate_cannot_be_created_manually(self):
        entry, missing = service_for("print_certificate").create_entry({"印签编号": "X"})
        assert entry is None and "下发印签" in missing[0]


class TestSpecGuardOnCreate:
    """标签瓶型必须与灌装批次一致。"""

    def test_label_spec_mismatch_rejected(self):
        svc = service_for("label_design")
        entry, missing = svc.create_entry({
            "产品名称": "错瓶型标签", "配料表": "蜂蜜", "营养成分": "糖80g",
            "关联灌装批次": 3, "瓶型规格": "500g六角玻璃瓶",
        })
        assert entry is None and "瓶型" in missing[0]

    def test_label_spec_auto_filled_from_filling(self):
        svc = service_for("label_design")
        entry, missing = svc.create_entry({
            "产品名称": "自动瓶型标签", "配料表": "蜂蜜", "营养成分": "糖80g",
            "关联灌装批次": 5,
        })
        assert entry is not None and entry["瓶型规格"] == "500g六角玻璃瓶"
