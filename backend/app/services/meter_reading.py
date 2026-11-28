"""仪表抄录领域服务。

换表起读处理规则：
- 普通抄表单仍要求「上次读数」；换表新表在「换表标记」为换表时允许起读未知（空值）。
- 空值表示起读未知，不得用 0 代算；真实填写 0 仍属已知起读，可正常计算。
- 实用度数 = 本次读数 - 起读；起读未知时实用度数为空（待补），与 0 度区分。
- 审核通过且异常标记非空时联动能耗分析报警；起读未知的用量不得作为异常用量上报。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.data_flow import run_all_flows_for_module
from app.services.metering import compute_usage, is_known_reading, round_number
from app.store import store


class MeterReadingService(BaseModuleService):
    MODULE = "meter_reading"
    ENTITY = "抄表单"
    OPERATION_TERM = "审核抄表"
    LIST_FIELDS = [
        "仪表编号", "安装位置", "上次读数", "本次读数", "抄录时间", "抄录人员",
        "异常标记", "换表标记", "起读凭据号", "统计区间", "备注说明",
    ]
    REQUIRED_FIELDS = ["仪表编号", "安装位置"]
    STATUS_ORDER = ["草稿", "待审核", "已审核", "已存档"]
    ACTION_RULES = {"审核抄表": "已审核", "退回重抄": "草稿", "存档记录": "已存档"}
    NEGATIVE_ACTIONS = ["退回重抄"]

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        is_replacement = str(values.get("换表标记") or "").strip() == "换表"
        if not is_replacement and not self._field_present(values.get("上次读数")):
            return None, ["上次读数"]
        entry, missing = super().create_entry(values)
        if entry is not None and not is_known_reading(entry.get("上次读数")):
            # 统一把空起读规整为 None，明确「未知」语义，与真实 0 分开
            entry["上次读数"] = None
            entry["换表标记"] = "换表"
        return entry, missing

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
        return [self.reading_view(dict(row)) for row in rows], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None
        return self.reading_view(dict(entry))

    def reading_view(self, entry: dict[str, Any]) -> dict[str, Any]:
        """仪表详情视图：补全起读状态与实用度数，供仪表详情和能耗签认核对。"""
        start_known = is_known_reading(entry.get("上次读数"))
        usage = compute_usage(entry.get("上次读数"), entry.get("本次读数"))
        entry["起读状态"] = "已确认" if start_known else "未知待补"
        entry["实用度数"] = "" if usage is None else round_number(usage)
        entry["可计算资格"] = start_known
        return entry

    def run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        entry, message = super().run_action(entry_id, action, values)
        if entry is not None and action == "审核抄表":
            downstream = run_all_flows_for_module(self.MODULE, entry)
            if downstream:
                message += f"，已联动触发{len(downstream)}条跨模块数据流"
        return entry, message
