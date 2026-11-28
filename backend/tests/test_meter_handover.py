"""换表起读端到端业务测试。

场景（统计期 2026-11）：
- 旧表已审核交接 60 度（抄表单 9 / 能耗记录 9 / 凭据 HAND-202611-01）；
- 新表已登记但起读未知，本次读数 140（抄表单 10 / 能耗记录 10）；
- 起读 100 迟到，补录后续办，不另计统计区间。

另覆盖：真实起读 0 与未知空值严格区分、空值请求不得把 140 当成异常用量。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _reset_store():
    """直接重置领域服务实际绑定的 store 表数据，避免 importlib.reload 造成的引用错位。"""
    from app.seed import SEED_ROWS
    import app.services.meter_reading as meter_module

    bound_store = meter_module.store  # 所有服务子模块共用同一个 store 对象
    bound_store._tables = {
        name: [dict(row) for row in rows] for name, rows in SEED_ROWS.items()
    }
    return bound_store


def _service(key):
    from app.services import service_for
    return service_for(key)


class TestNullVsZeroReading:
    def test_unknown_start_can_register_but_zero_is_known(self):
        """换表新表缺起读可登记；真实填写 0 视为已确认起读。"""
        store = _reset_store()
        meter_svc = _service("meter_reading")
        # 非换表单缺上次读数仍不能登记
        entry, missing = meter_svc.create_entry({
            "仪表编号": "M-X1", "安装位置": "临时柜", "本次读数": "10",
        })
        assert entry is None and missing == ["上次读数"]

        # 换表新表缺起读允许登记，起读状态为「未知待补」
        entry, missing = meter_svc.create_entry({
            "仪表编号": "M-X1", "安装位置": "临时柜", "换表标记": "换表",
            "上次读数": "", "本次读数": "140", "统计区间": "2026-11",
        })
        assert entry is not None and missing == []
        view = meter_svc.get_entry(entry["id"])
        assert view["起读状态"] == "未知待补"
        assert view["实用度数"] == ""
        assert view["可计算资格"] is False

        # 真实起读 0：有可计算资格，140 - 0 = 140
        zero_entry, _ = meter_svc.create_entry({
            "仪表编号": "M-X2", "安装位置": "临时柜", "换表标记": "换表",
            "上次读数": "0", "本次读数": "140", "统计区间": "2026-11",
        })
        zero_view = meter_svc.get_entry(zero_entry["id"])
        assert zero_view["起读状态"] == "已确认"
        assert zero_view["实用度数"] == 140
        assert zero_view["可计算资格"] is True

    def test_null_start_not_treated_as_abnormal_usage(self):
        """起读未知的抄表即使带异常标记，审核后也不得把 140 作为异常用量联动。"""
        store = _reset_store()
        meter_svc = _service("meter_reading")
        entry, _ = meter_svc.create_entry({
            "仪表编号": "M-ALM", "安装位置": "告警柜", "换表标记": "换表",
            "上次读数": "", "本次读数": "140", "异常标记": "待核查",
            "统计区间": "2026-11",
        })
        before = len(store.rows("energy_usage"))
        meter_svc.run_action(entry["id"], "审核抄表")
        after = len(store.rows("energy_usage"))
        assert before == after  # 未产生把 140 当异常用量的能耗记录


class TestHandoverFlow:
    def test_seed_scenario_links_old_and_new_meter(self):
        """种子数据：旧表 60 度已审核，新表起读未知、本次 140。"""
        store = _reset_store()
        meter_svc = _service("meter_reading")
        old_view = meter_svc.get_entry(9)
        new_view = meter_svc.get_entry(10)
        assert old_view["实用度数"] == 60
        assert old_view["起读状态"] == "已确认"
        assert new_view["起读状态"] == "未知待补"
        assert new_view["实用度数"] == ""

        handover_svc = _service("meter_handover")
        credential = handover_svc.get_entry(1)
        assert credential["凭据编号"] == "HAND-202611-01"
        assert credential["旧表用量"] == 60
        assert credential["起读状态"] == "未知待补"
        assert credential["旧表结转资格"] is True

    def test_signoff_blocked_while_start_unknown(self):
        """起读未知时新表能耗不能正式签认，且不能按 0 代算出 140。"""
        store = _reset_store()
        energy_svc = _service("energy_usage")
        entry, msg = energy_svc.run_action(10, "签认能耗")
        assert entry is None
        assert "起读未知" in msg
        # 记录仍停留原状态，用电度数未被写成 140
        row = store.find("energy_usage", 10)
        assert row["status"] == "待签认"
        assert row.get("用电度数", "") in ("", None)

    def test_old_meter_can_be_signed_and_carried_over_first(self):
        """旧表 60 度先签认，财务在新表起读补齐前即可办理结转。"""
        store = _reset_store()
        energy_svc = _service("energy_usage")
        # 财务月账前的资格检查：旧表可结转、新表待补
        check = energy_svc.finance_carryover_check("2026-11")
        by_id = {item["id"]: item for item in check["items"]}
        assert by_id[9]["可结转"] is True
        assert by_id[9]["实用度数"] == 60
        assert by_id[10]["可结转"] is False
        assert by_id[10]["起读确认状态"] == "未知待补"
        assert check["待补起读条数"] == 1

        # 先办本期已有读数的签认（旧表段）
        signed, msg = energy_svc.run_action(9, "签认能耗")
        assert signed is not None and signed["status"] == "已签认"
        # 财务尝试结转这 60 度
        carried, msg = energy_svc.run_action(9, "财务结转")
        assert carried is not None
        assert carried["财务结转状态"] == "已结转"
        # 新表段仍不能结转（未审核且起读未知，两条理由任一均构成拦截）
        blocked, block_msg = energy_svc.run_action(10, "财务结转")
        assert blocked is None
        assert "起读未知" in block_msg or "尚未审核" in block_msg

    def test_supplement_start_then_resume_without_new_period(self):
        """补录起读 100 后从原待办续办：新表实用 40、全期合计 100，统计区间不变。"""
        store = _reset_store()
        handover_svc = _service("meter_handover")
        meter_svc = _service("meter_reading")
        energy_svc = _service("energy_usage")

        # 空值补录应被拒绝，不能用空值代替起读
        rejected, reject_msg = handover_svc.run_action(1, "补录起读", {"新表起读": ""})
        assert rejected is None and "真实读数" in reject_msg

        # 迟到的起读 100 补录，沿用原统计区间
        updated, msg = handover_svc.run_action(1, "补录起读", {"新表起读": "100"})
        assert updated is not None
        assert updated["统计区间"] == "2026-11"
        assert updated["起读状态"] == "未知待补" or updated["status"] == "待补起读"

        # 凭据签认后回写新表起读与能耗凭据
        confirmed, msg = handover_svc.run_action(1, "签认凭据")
        assert confirmed is not None and confirmed["status"] == "已确认"
        assert confirmed["新表实用度数"] == 40
        assert confirmed["全期合计"] == 100

        new_meter = meter_svc.get_entry(10)
        assert new_meter["上次读数"] == "100"
        assert new_meter["实用度数"] == 40
        assert new_meter["起读凭据号"] == "HAND-202611-01"

        # 原待办续办签认，不另计统计区间；新表段按凭据算出 40 而非 140
        signed, msg = energy_svc.run_action(10, "签认能耗")
        assert signed is not None and signed["status"] == "已签认"
        assert signed["统计区间"] == "2026-11"
        assert signed["关联实用度数"] == 40
        assert signed["用电度数"] == "40"

        # 全期合计核对
        summary = energy_svc.period_summary("2026-11")
        assert summary["全期合计"] == 100
        assert summary["待补起读表段"] == []

    def test_credential_signoff_blocked_until_start_known(self):
        """凭据在起读未知时不能正式签认。"""
        store = _reset_store()
        handover_svc = _service("meter_handover")
        rejected, msg = handover_svc.run_action(1, "签认凭据")
        assert rejected is None and "起读尚未知" in msg


class TestZeroStartInstance:
    def test_actual_zero_start_computes_140(self):
        """单独实例：真实起读 0、本次 140，应算 140 而不是缺数。"""
        store = _reset_store()
        meter_svc = _service("meter_reading")
        energy_svc = _service("energy_usage")
        meter, _ = meter_svc.create_entry({
            "仪表编号": "M-ZERO", "安装位置": "零起读柜", "换表标记": "换表",
            "上次读数": "0", "本次读数": "140", "统计区间": "2026-11",
        })
        meter_svc.run_action(meter["id"], "审核抄表")
        energy, _ = energy_svc.create_entry({
            "设备编号": "M-ZERO", "用气立方": "0", "统计区间": "2026-11",
            "关联抄表单": str(meter["id"]),
        })
        signed, msg = energy_svc.run_action(energy["id"], "签认能耗")
        assert signed is not None
        assert signed["关联实用度数"] == 140
        assert signed["用电度数"] == "140"


class TestStandaloneEnergyRecord:
    def test_unlinked_record_is_distinct_from_unknown_start(self):
        """无关联抄表的历史能耗记录显示「未关联抄表」，与未知待补区分且可正常签认。"""
        store = _reset_store()
        energy_svc = _service("energy_usage")
        view = energy_svc.get_entry(1)  # 种子里 2026-09 的独立能耗记录
        assert view["起读确认状态"] == "未关联抄表"
        assert view["可签认资格"] is True
        signed, msg = energy_svc.run_action(1, "签认能耗")
        assert signed is not None and signed["status"] == "已签认"

        check = energy_svc.finance_carryover_check()
        unlinked = next(item for item in check["items"] if item["id"] == 1)
        assert unlinked["起读确认状态"] == "未关联抄表"
        # 未关联抄表不计入「待补起读」
        assert all(item["起读确认状态"] != "未知待补" or item["id"] == 10
                   for item in check["items"])

    def test_invalid_action_is_rejected(self):
        """能耗服务对未登记动作返回失败，不改变状态。"""
        store = _reset_store()
        energy_svc = _service("energy_usage")
        result, msg = energy_svc.run_action(1, "不存在的动作")
        assert result is None
        assert "不属于" in msg
        assert store.find("energy_usage", 1)["status"] == "草稿"
