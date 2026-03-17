'''
Description: 
Author: zyq
Date: 2026-03-02 15:38:35
LastEditors: zyq
LastEditTime: 2026-03-04 18:10:52
'''


from __future__ import annotations

from decimal import Decimal
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, field_validator


def _normalize_ocr_result_list(value: Any) -> list[str]:
    if isinstance(value, str):
        normalized = [value]
    elif isinstance(value, list):
        normalized = value
    elif isinstance(value, tuple):
        normalized = list(value)
    else:
        raise ValueError("ocr_result must be a string or list of strings")

    filtered: list[str] = []
    for item in normalized:
        if not isinstance(item, str):
            raise ValueError("ocr_result item must be a string")
        if item.strip():
            filtered.append(item)

    if not filtered:
        raise ValueError("ocr_result must contain at least one non-empty item")
    return filtered


class UserInfo(BaseModel):
    username: str = Field(..., description="用户名")
    userlevel: str = Field(..., description="用户职级")


class TravelRevieRuleType(str, Enum):
    """Travel review rule type."""

    Ticket = "ticket"  # 票面规则
    Allowance = "allowance"  # 补助规则
    Other = "other"  # 其他规则


class TravelReviewRule(BaseModel):
    rule_content: str = Field(..., description="规则内容")
    rule_type: TravelRevieRuleType = Field(..., description="规则类型")


class TravelCreateRequest(BaseModel):
    ocr_result: list[str] = Field(..., description="OCR识别结果列表")
    enabled_ocr_preprocess: bool = Field(
        False, description="是否启用 OCR 预处理节点"
    )
    user_info: UserInfo = Field(..., description="用户基础信息")
    review_rules: list[TravelReviewRule] = Field(..., description="审查规则表")

    @field_validator("ocr_result", mode="before")
    @classmethod
    def validate_ocr_result(cls, value: Any) -> list[str]:
        return _normalize_ocr_result_list(value)


class TravelCreateResponseData(BaseModel):
    travel_task_id: str = Field(..., description="差旅报销任务id")


class TravelDetail(BaseModel):
    travel_from: str = Field("", description="出发地")
    travel_from_time: str = Field("", description="出发地时间")
    travel_to: str = Field("", description="目的地")
    travel_to_time: str = Field("", description="目的地时间")
    ticket_type: str = Field("", description="票据类型（transportation|lodging|other）")
    travel_transportation_type: str = Field("", description="交通工具类型")
    travel_transportation_cost: Decimal = Field(Decimal("0"), description="交通费")
    travel_days: int = Field(0, description="出差天数")
    lodging_days: int = Field(0, description="住宿天数")
    lodging_cost: Decimal = Field(Decimal("0"), description="住宿费")
    travel_food_cost: Decimal = Field(Decimal("0"), description="伙食费")
    travel_ground_cost: Decimal = Field(Decimal("0"), description="市内路费")
    travel_other_cost: list[OtherCostItem] = Field(
        default_factory=list, description="其他费用明细（结构化）"
    )
    travel_other_cost_desc: str = Field("", description="其他费用说明（需计入总额）")
    need_checked: list[NeedCheckedItem] = Field(
        default_factory=list, description="需人工复核项"
    )
    travel_total_cost: Decimal = Field(Decimal("0"), description="分项合计金额")
    travel_total_cost_reason: str = Field("", description="小计计算说明（含上限处理）")


class TripSegment(BaseModel):
    segment_index: int = Field(1, description="分段序号（从1开始）")
    travel_from: str = Field("", description="出发地")
    travel_from_time: str = Field("", description="出发地时间")
    travel_to: str = Field("", description="目的地")
    travel_to_time: str = Field("", description="目的地时间")
    travel_transportation_type: str = Field("", description="交通工具类型")


class TripSplitResult(BaseModel):
    trip_segments: list[TripSegment] = Field(
        default_factory=list, description="行程分段列表"
    )


class SegmentLocationMapping(BaseModel):
    segment_index: int = Field(..., description="分段序号（从1开始）")
    travel_from_mapped: str = Field("", description="映射后的出发地")
    travel_to_mapped: str = Field("", description="映射后的目的地")


class LocationNormalizeResult(BaseModel):
    segment_locations: list[SegmentLocationMapping] = Field(
        default_factory=list, description="分段地点映射结果"
    )


class TravelQueryResponseData(BaseModel):
    task_id: str = Field(..., description="任务id")
    task_status: str = Field(..., description="任务状态")
    failed_reason: str = Field("", description="失败原因")
    travel_details: list[TravelDetail] = Field(..., description="任务详情")
    travel_outof_standard_desc: str = Field("", description="超标说明（仅超标项）")


class ReceiptItem(BaseModel):
    category: str = Field("", description="票据类别")
    amount: Decimal = Field(Decimal("0"), description="金额")
    currency: str = Field("CNY", description="币种")
    date: str = Field("", description="日期")
    from_location: str = Field("", description="出发地")
    to_location: str = Field("", description="目的地")
    description: str = Field("", description="票据描述")
    transport_type: str = Field("", description="交通工具类型")
    seat_class: str = Field("", description="座席/舱位等级")
    fare_amount: Decimal = Field(Decimal("0"), description="票价金额")
    total_amount: Decimal = Field(Decimal("0"), description="合计金额")
    tax_amount: Decimal = Field(Decimal("0"), description="税费金额")
    fuel_fee: Decimal = Field(Decimal("0"), description="燃油附加费")
    lodging_nights: int = Field(0, description="住宿晚数")
    lodging_city: str = Field("", description="住宿城市")
    lodging_hotel_name: str = Field("", description="酒店名称")
    lodging_hotel_amount: Decimal = Field(Decimal("0"), description="酒店住宿票据的总金额")
    lodging_city_std: str = Field("", description="住宿规范化城市（xx市/xx县）")
    lodging_city_source: str = Field(
        "none", description="住宿城市来源（lodging_city|hotel_name|description|none）"
    )
    lodging_city_confidence: float = Field(0.0, description="住宿城市置信度（0-1）")
    lodging_city_evidence: str = Field("", description="住宿城市识别证据")
    lodging_invoice_date: str = Field("", description="住宿开票日期（YYYY-MM-DD）")
    lodging_checkin_date: str = Field("", description="住宿入住日期（YYYY-MM-DD）")
    lodging_checkout_date: str = Field("", description="住宿离店日期（YYYY-MM-DD）")
    lodging_date_source: str = Field(
        "none", description="住宿日期来源（invoice_date|checkin_checkout|none）"
    )
    lodging_nights_source: str = Field(
        "none",
        description="住宿晚数来源（explicit|derived_from_dates|description_regex|default_1）",
    )


class StructuredOCR(BaseModel):
    raw_text: str = Field("", description="OCR原始文本")
    normalized_text: str = Field("", description="OCR规范化文本")
    items: list[ReceiptItem] = Field(default_factory=list, description="票据条目列表")


class OcrPreprocessResult(BaseModel):
    normalized_text: str = Field("", description="预处理后的规范文本块")


class StandardIssue(BaseModel):
    issue_code: str = Field("", description="问题编码")
    message: str = Field("", description="人类可读说明")
    evidence: list[str] = Field(default_factory=list, description="证据列表")


class NeedCheckedItem(BaseModel):
    key_name: str = Field("", description="需复核字段路径")
    amount: Decimal = Field(Decimal("0"), description="涉及金额")
    need_checked_reason: str = Field("", description="需复核原因")
    rule_refs: list[str] = Field(default_factory=list, description="规则引用")
    evidence: list[str] = Field(default_factory=list, description="辅助证据")


class OtherCostItem(BaseModel):
    name: str = Field("", description="费用名称")
    amount: Decimal = Field(Decimal("0"), description="费用金额")
    include_in_total: bool = Field(True, description="是否计入合计")
    note: str = Field("", description="补充说明")
    rule_refs: list[str] = Field(default_factory=list, description="规则引用")
    need_checked: bool = Field(False, description="是否需要人工复核")
    need_checked_reason: str = Field("", description="需复核原因")


class SegmentCostResult(BaseModel):
    segment_index: int = Field(..., description="分段序号（从 1 开始）")
    transportation_cost: Decimal = Field(Decimal("0"), description="交通费")
    lodging_cost: Decimal = Field(Decimal("0"), description="住宿费")
    lodging_nights: int = Field(0, description="住宿晚数")
    allowance_days: int = Field(0, description="补助天数")
    food_cost: Decimal = Field(Decimal("0"), description="伙食补助金额")
    ground_cost: Decimal = Field(Decimal("0"), description="市内交通补助金额")
    other_cost_items: list[OtherCostItem] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list, description="计算说明")
    out_of_standard: list[StandardIssue] = Field(default_factory=list)
    need_checked_items: list[NeedCheckedItem] = Field(
        default_factory=list, description="需人工复核项"
    )


class DailySubsidy(BaseModel):
    date: str = Field("", description="补助日期")
    destination: str = Field("", description="当日目的地")
    food_allowance: Decimal = Field(Decimal("0"), description="伙食补助金额")
    ground_allowance: Decimal = Field(Decimal("0"), description="市内交通补助金额")
    reason: str = Field("", description="计算说明")


class BranchResult(BaseModel):
    branch_type: str = Field("", description="ticket|allowance|other")
    segment_results: list[SegmentCostResult] = Field(default_factory=list)
    daily_subsidies: list[DailySubsidy] = Field(default_factory=list)


class LodgingTimelineResult(BaseModel):
    in_range_details: list[TravelDetail] = Field(
        default_factory=list, description="行程内住宿独立记录"
    )
    anomaly_details: list[TravelDetail] = Field(
        default_factory=list, description="异常住宿独立记录（统一末尾展示）"
    )


class LodgingRuleEvalItem(BaseModel):
    detail_index: int = Field(..., description="住宿记录索引")
    approved_lodging_cost: Decimal = Field(
        Decimal("0"), description="规则评估后的可报销住宿金额"
    )
    reasons: list[str] = Field(default_factory=list, description="金额说明")
    out_of_standard: list[StandardIssue] = Field(default_factory=list)
    need_checked_items: list[NeedCheckedItem] = Field(default_factory=list)


class LodgingRuleEvalResult(BaseModel):
    items: list[LodgingRuleEvalItem] = Field(
        default_factory=list, description="住宿规则评估结果"
    )


class AllowancePolicy(BaseModel):
    user_level_category: str = Field("", description="用户等级归类")
    food_subsidy_enabled: bool = Field(False, description="是否启用伙食补助")
    food_per_day: Decimal = Field(Decimal("0"), description="伙食补助日标准")
    food_per_day_by_location: dict[str, Decimal] = Field(
        default_factory=dict, description="按目的地的伙食补助日标准"
    )
    ground_subsidy_enabled: bool = Field(False, description="是否启用市内交通补助")
    ground_per_day: Decimal = Field(Decimal("0"), description="市内交通补助日标准")
    ground_per_day_by_location: dict[str, Decimal] = Field(
        default_factory=dict, description="按目的地的市内交通补助日标准"
    )
    notes: str = Field("", description="补充说明")


class TravelTaskMetadata(BaseModel):
    ocr_result: list[str] = Field(default_factory=list, description="OCR识别结果列表")
    enabled_ocr_preprocess: bool = Field(
        False, description="是否启用 OCR 预处理节点"
    )
    preprocessed_ocr_result: list[str] = Field(
        default_factory=list, description="预处理后的 OCR 结果列表"
    )
    user_info: UserInfo = Field(..., description="用户基础信息")
    review_rules: list[TravelReviewRule] = Field(
        default_factory=list, description="审查规则表"
    )
    travel_details: list[TravelDetail] = Field(
        default_factory=list, description="行程明细列表"
    )
    travel_outof_standard_desc: str = Field("", description="超标说明（仅超标项）")
    failed_reason: str = Field("", description="失败原因")
    extra: dict[str, Any] = Field(default_factory=dict, description="扩展数据")

    @field_validator("ocr_result", "preprocessed_ocr_result", mode="before")
    @classmethod
    def validate_ocr_result_list(cls, value: Any) -> list[str]:
        if value in (None, "", [], ()):
            return []
        return _normalize_ocr_result_list(value)
