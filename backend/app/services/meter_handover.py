"""换表起读凭据领域服务。

换表交接时出具一份可核对的起读凭据：
- 旧表交接读数（如 60 度）先确认，供财务在同一统计期结转；
- 新表起读迟到时凭据保持「待补起读」，补录后才「已确认」；
- 补录起读沿用原统计区间续办，不另开一个统计区间；
- 凭据确认后回写新表抄表单的上次读数，并同步能耗记录的起读凭据。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.metering import compute_usage, is_known_reading, round_number
from app.store import store


class MeterHandoverService(BaseModuleService):
    MODULE = "meter_handover"
    ENTITY = "换表起读凭据"
    OPERATION_TERM = "签认凭据"
    LIST_FIELDS = [
        "凭据编号", "仪表编号", "统计区间", "旧表末次读数", "旧表交接读数",
        "新表起读", "新表本次读数", "关联抄表单", "登记人员", "凭据状态说明", "备注说明",
    ]
    REQUIRED_FIELDS = ["凭据编号", "仪表编号", "统计区间", "旧表交接读数"]
    STATUS_ORDER = ["草稿", "待补起读", "已确认"]
    ACTION_RULES = {
        "签认凭据": "已确认",
        "补录起读": "待补起读",
    }
    NEGATIVE_ACTIONS: list[str] = []

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super().create_entry(values)
        if entry is None:
            return entry, missing
        if not is_known_reading(entry.get("新表起读")):
            entry["新表起读"] = None
            entry["status"] = "待补起读"
            entry["pending"] = True
            entry["凭据状态说明"] = "新表起读未到，待补录后续办"
        else:
            entry["凭据状态说明"] = "起读齐备，待签认"
        return entry, []

    def list_entries(
        self,
        *,
        filters: dict[str, str] | None = None,
        keyword: str | None = None,
        status: str | None = None,
        page: int = 1,
        size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        rows, total = super().list_entries(
            filters=filters, keyword=keyword, status=status, page=page, size=size)
        return [self.handover_view(dict(row)) for row in rows], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None
        return self.handover_view(dict(entry))

    def handover_view(self, entry: dict[str, Any]) -> dict[str, Any]:
        """凭据核对视图：新表实用度数、全期合计与旧表结转资格。"""
        start_known = is_known_reading(entry.get("新表起读"))
        new_usage = compute_usage(entry.get("新表起读"), entry.get("新表本次读数"))
        old_usage = compute_usage(entry.get("旧表末次读数"), entry.get("旧表交接读数"))
        parts = [value for value in (old_usage, new_usage) if value is not None]
        period_total = round(sum(parts)) if parts else None
        entry["起读状态"] = "已确认" if start_known else "未知待补"
        entry["新表实用度数"] = "" if new_usage is None else round_number(new_usage)
        entry["旧表用量"] = "" if old_usage is None else round_number(old_usage)
        entry["全期合计"] = "" if period_total is None else round_number(period_total)
        entry["旧表结转资格"] = self._old_meter_carryover_ready(entry)
        return entry

    @staticmethod
    def _old_meter_carryover_ready(entry: dict[str, Any]) -> bool:
        """旧表段结转资格：旧表交接读数已确认且对应抄表单已审核。"""
        if not is_known_reading(entry.get("旧表交接读数")):
            return False
        for row in store.rows("meter_reading"):
            if str(row.get("仪表编号", "")) == str(entry.get("仪表编号", "")) \
                    and row.get("status") == "已审核":
                return True
        return False

    def run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action not in self.ACTION_RULES:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        if action == "补录起读":
            new_start = (values or {}).get("新表起读")
            if not self._field_present(new_start):
                return None, "补录起读必须提供真实读数（含 0），空值不能代替起读"
            entry["新表起读"] = new_start
            entry["status"] = "待补起读"
            entry["pending"] = True
            entry["凭据状态说明"] = "起读已补录，待签认"
            return self.handover_view(dict(entry)), "换表起读凭据已补录，沿用原统计区间待签认"

        if action == "签认凭据":
            if not is_known_reading(entry.get("新表起读")):
                return None, "新表起读尚未知，不能正式签认；请先补录起读再续办"
            entry["status"] = "已确认"
            entry["pending"] = False
            entry["abnormal"] = False
            entry["凭据状态说明"] = "起读凭据已签认，可作能耗核对依据"
            self._propagate_to_meter_and_energy(entry)
            return self.handover_view(dict(entry)), "换表起读凭据已签认，已回写新表起读与能耗凭据"

        target = self.ACTION_RULES[action]
        entry["status"] = target
        return self.handover_view(dict(entry)), f"{self.ENTITY}已{action}"

    def _propagate_to_meter_and_energy(self, entry: dict[str, Any]) -> None:
        """凭据签认后回写新表起读，并把凭据号同步给同统计期的能耗记录。"""
        meter_id = str(entry.get("关联抄表单", "")).strip()
        target_meter = None
        if meter_id:
            target_meter = store.find("meter_reading", int(meter_id)) if meter_id.isdigit() else None
        if target_meter is None:
            for row in store.rows("meter_reading"):
                if str(row.get("仪表编号", "")) == str(entry.get("仪表编号", "")) \
                        and not is_known_reading(row.get("上次读数")):
                    target_meter = row
                    break
        if target_meter is not None:
            target_meter["上次读数"] = entry["新表起读"]
            target_meter["起读凭据号"] = entry["凭据编号"]
            target_meter["换表标记"] = "换表"
        for row in store.rows("energy_usage"):
            if str(row.get("设备编号", "")) == str(entry.get("仪表编号", "")) \
                    and str(row.get("统计区间", "")) == str(entry.get("统计区间", "")):
                row["起读凭据号"] = entry["凭据编号"]
                row["起读确认状态"] = "已确认"
