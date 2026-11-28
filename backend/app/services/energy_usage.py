"""能耗分析领域服务。

签认与结转规则：
- 签认能耗必须读到可核对的起读凭据：关联抄表单起读已确认（含真实 0）才可签认；
  起读未知时挂起，不能用 0 代算，也不得把本次读数（如 140）当成已签异常用量。
- 财务结转只认已审核且起读确认的表段：旧表 60 度可在新表起读补齐前先结转；
  缺数表段仍挂在原统计期，补录后从原待办续办，不另计统计区间。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.metering import compute_usage, is_known_reading, round_number
from app.store import store


class EnergyUsageService(BaseModuleService):
    MODULE = "energy_usage"
    ENTITY = "能耗记录"
    OPERATION_TERM = "签认能耗"
    LIST_FIELDS = [
        "设备编号", "用电度数", "用气立方", "用水吨数", "统计区间", "记录人员",
        "同比变化", "关联抄表单", "起读凭据号", "起读确认状态", "财务结转状态", "备注说明",
    ]
    REQUIRED_FIELDS = ["设备编号", "用气立方"]
    STATUS_ORDER = ["草稿", "待签认", "已签认", "已报审"]
    ACTION_RULES = {"签认能耗": "已签认", "申报异常": "待签认", "上报审核": "已报审"}
    NEGATIVE_ACTIONS = []

    # ------------------------------------------------------------------
    # 视图：把起读凭据、实用度数、签认/结转资格补到详情与列表
    # ------------------------------------------------------------------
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
        return [self.energy_view(dict(row)) for row in rows], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None
        return self.energy_view(dict(entry))

    def linked_meter(self, entry: dict[str, Any]) -> dict[str, Any] | None:
        """按关联抄表单 ID 定位，缺省时按同统计期同仪表编号匹配；不跨期、不跨号关联。"""
        link = str(entry.get("关联抄表单", "")).strip()
        if link and link.isdigit():
            meter = store.find("meter_reading", int(link))
            if meter is not None:
                return meter
        period = str(entry.get("统计区间", ""))
        if not period:
            return None
        for row in store.rows("meter_reading"):
            if str(row.get("仪表编号", "")) != str(entry.get("设备编号", "")):
                continue
            meter_period = str(row.get("统计区间") or row.get("抄录时间", ""))[:7]
            if meter_period == period:
                return row
        return None

    def energy_view(self, entry: dict[str, Any]) -> dict[str, Any]:
        meter = self.linked_meter(entry)
        start_known = bool(meter and is_known_reading(meter.get("上次读数")))
        usage = compute_usage(meter.get("上次读数"), meter.get("本次读数")) if meter else None
        if meter is None:
            # 历史独立能耗记录无关联抄表，与「起读未知待补」区分
            entry["起读确认状态"] = "未关联抄表"
            entry["可签认资格"] = True
        else:
            entry["起读确认状态"] = "已确认" if start_known else "未知待补"
            entry["可签认资格"] = start_known
        entry["关联实用度数"] = "" if usage is None else round_number(usage)
        eligible, reason = self._carryover_eligible(entry, meter)
        entry["结转资格"] = eligible
        entry["结转说明"] = reason
        entry["财务结转状态"] = entry.get("财务结转状态") or "未结转"
        return entry

    # ------------------------------------------------------------------
    # 动作
    # ------------------------------------------------------------------
    def run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        if action == "财务结转":
            return self._finance_carryover(entry)

        if action in ("签认能耗", "申报异常"):
            meter = self.linked_meter(entry)
            if meter is not None:
                # 关联到抄表的表段必须先确认起读；未知起读不能用 0 代算
                if not is_known_reading(meter.get("上次读数")):
                    return None, (
                        "关联抄表单起读未知，不能用 0 代算用量；请补齐换表起读凭据后，"
                        "在原统计期待办中续办签认"
                    )
                credential = str(meter.get("起读凭据号") or entry.get("起读凭据号") or "").strip()
                if not credential:
                    # 起读已确认的常规抄表，签认时生成可核对的起读凭据号
                    credential = f"BASIS-{meter.get('id')}"
                entry["起读凭据号"] = credential
                meter["起读凭据号"] = credential
                entry["起读确认状态"] = "已确认"
                usage = compute_usage(meter.get("上次读数"), meter.get("本次读数"))
                if usage is not None:
                    entry["用电度数"] = str(round_number(usage))
        result, message = super().run_action(entry_id, action, values)
        if result is None:
            return None, message
        return self.energy_view(entry), message

    # ------------------------------------------------------------------
    # 财务结转
    # ------------------------------------------------------------------
    def _carryover_eligible(
        self,
        entry: dict[str, Any],
        meter: dict[str, Any] | None = None,
    ) -> tuple[bool, str]:
        meter = meter if meter is not None else self.linked_meter(entry)
        if meter is None:
            return False, "缺少关联抄表单，无法核对结转用量"
        if meter.get("status") != "已审核":
            return False, f"抄表单 {meter.get('id')} 尚未审核，不具备结转资格"
        if not is_known_reading(meter.get("上次读数")):
            return False, "起读未知不能按 0 代算，待起读凭据补齐后仍在原统计期续办"
        usage = compute_usage(meter.get("上次读数"), meter.get("本次读数"))
        if usage is None:
            return False, "实用度数无法计算，暂不具备结转资格"
        return True, f"已审核表段实用 {round_number(usage)} 度，可结转"

    def _finance_carryover(self, entry: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        if str(entry.get("财务结转状态") or "") == "已结转":
            return self.energy_view(entry), "该表段已办理结转，无需重复办理"
        eligible, reason = self._carryover_eligible(entry)
        if not eligible:
            # 资格不足不改任何状态，更不能制造异常用量
            return None, f"财务结转被拦截：{reason}"
        entry["财务结转状态"] = "已结转"
        return self.energy_view(entry), f"财务结转已办理（{reason}）"

    def finance_carryover_check(self, period: str | None = None) -> dict[str, Any]:
        """月账到达前的结转资格检查：财务可逐条核对哪些表段能先结转。"""
        items: list[dict[str, Any]] = []
        for row in store.rows(self.MODULE):
            if period and str(row.get("统计区间", "")) != period:
                continue
            meter = self.linked_meter(row)
            eligible, reason = self._carryover_eligible(row, meter)
            usage = None
            if meter is not None:
                usage = compute_usage(meter.get("上次读数"), meter.get("本次读数"))
            if meter is None:
                start_status = "未关联抄表"
            elif is_known_reading(meter.get("上次读数")):
                start_status = "已确认"
            else:
                start_status = "未知待补"
            items.append({
                "id": row.get("id"),
                "设备编号": row.get("设备编号"),
                "统计区间": row.get("统计区间"),
                "起读确认状态": start_status,
                "实用度数": "" if usage is None else round_number(usage),
                "可结转": eligible,
                "结转状态": row.get("财务结转状态") or "未结转",
                "说明": reason,
            })
        return {
            "统计区间": period or "全部",
            "可结转条数": sum(1 for item in items if item["可结转"]),
            "待补起读条数": sum(1 for item in items if item["起读确认状态"] == "未知待补"),
            "items": items,
        }

    def period_summary(self, period: str) -> dict[str, Any]:
        """同一统计期全期合计：起读齐备的表段求和，缺起读表段单列待补。"""
        total = 0.0
        segments: list[dict[str, Any]] = []
        pending: list[dict[str, Any]] = []
        for row in store.rows("meter_reading"):
            meter_period = str(row.get("统计区间") or row.get("抄录时间", ""))[:7]
            if meter_period != period:
                continue
            usage = compute_usage(row.get("上次读数"), row.get("本次读数"))
            segment = {
                "抄表单": row.get("id"),
                "仪表编号": row.get("仪表编号"),
                "起读状态": "已确认" if is_known_reading(row.get("上次读数")) else "未知待补",
                "实用度数": "" if usage is None else round_number(usage),
                "状态": row.get("status"),
            }
            if usage is None:
                pending.append(segment)
            else:
                total += usage
                segments.append(segment)
        return {
            "统计区间": period,
            "全期合计": round_number(total),
            "已计算表段": segments,
            "待补起读表段": pending,
        }
