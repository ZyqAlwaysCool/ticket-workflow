'''
Description: 
Author: zyq
Date: 2026-03-02 15:38:35
LastEditors: zyq
LastEditTime: 2026-03-09 15:58:56
'''


from __future__ import annotations

import json
import re
from datetime import datetime
from decimal import Decimal
from typing import Any

from loguru import logger
from pocketflow import AsyncNode

from agents.travel.schemas import ReceiptItem, StructuredOCR, UserInfo
from agents.travel.workflow.executors.llm_executor import LLMExecutor
from agents.travel.workflow.utils import normalize_seat_class, normalize_transport_type

_DATE_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
    "%Y年%m月%d日 %H:%M",
    "%Y年%m月%d日",
)
_CITY_PATTERN = re.compile(r"([\u4e00-\u9fa5]{2,12}(?:市|县))")
_HOTEL_PATTERN = re.compile(r"([\u4e00-\u9fa5]{2,12})(?:酒店|宾馆|客栈|民宿|公寓|旅馆)")
_REMARK_SECTION_PATTERN = re.compile(
    r"备注\s*(?P<content>.*?)(?=\n\s*(?:开票人|收款人|复核|销售方信息|购买方信息|电子发票|$))",
    re.S,
)
_TRAVEL_DATE_PATTERN = re.compile(r"(?P<date>\d{4}[/-]\d{1,2}[/-]\d{1,2})")
_TRAVEL_ROUTE_PATTERN = re.compile(
    r"(?P<from>[\u4e00-\u9fa5]{2,12})\s*[-—至到]\s*(?P<to>[\u4e00-\u9fa5]{2,12})"
)
_FLIGHT_NO_PATTERN = re.compile(r"\b(?P<flight>[A-Z]{2}\d{3,4})\b")
_SEAT_KEYWORD_PATTERN = re.compile(
    r"(?P<seat>头等舱|公务舱|商务舱|经济舱|一等舱|二等舱|三等舱|商务座|特等座|一等座|二等座|一等软座|二等软座|软卧|硬卧|软座|硬座|无座|[A-Z]舱)"
)
_TRANSPORT_SUFFIXES = (
    "东站",
    "西站",
    "南站",
    "北站",
    "站",
    "机场",
    "航站楼",
    "T1",
    "T2",
)
_VALID_CITY_SOURCES = {"lodging_city", "hotel_name", "description", "none"}
_VALID_DATE_SOURCES = {"invoice_date", "checkin_checkout", "none"}
_VALID_NIGHTS_SOURCES = {
    "explicit",
    "derived_from_dates",
    "description_regex",
    "default_1",
    "none",
}


def _parse_datetime(value: str) -> datetime | None:
    if not value:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def _to_iso_date(value: str) -> str:
    dt = _parse_datetime((value or "").strip())
    if dt is None:
        return ""
    return dt.strftime("%Y-%m-%d")


def _canonical_city_name(raw: str) -> str:
    source = (raw or "").strip().replace(" ", "")
    if not source:
        return ""
    city_match = _CITY_PATTERN.search(source)
    if city_match:
        return city_match.group(1)
    value = source
    for suffix in _TRANSPORT_SUFFIXES:
        if value.endswith(suffix):
            value = value[: -len(suffix)]
            break
    if value.endswith(("东", "西", "南", "北")) and len(value) > 2:
        value = value[:-1]
    if not value:
        return ""
    if value.endswith(("市", "县")):
        return value
    return f"{value}市"


def _extract_city_from_text(text: str) -> str:
    source = (text or "").strip()
    if not source:
        return ""
    city_match = _CITY_PATTERN.search(source)
    if city_match:
        return _canonical_city_name(city_match.group(1))
    hotel_match = _HOTEL_PATTERN.search(source)
    if not hotel_match:
        return ""
    return _canonical_city_name(hotel_match.group(1))


def _normalize_category(item: StructuredOCR) -> None:
    allowed = {"transportation", "lodging", "food", "ground", "other"}
    for receipt in item.items:
        if receipt.category in allowed:
            continue
        content = (
            f"{receipt.category} {receipt.description} {receipt.transport_type}".strip()
        )
        if any(token in content for token in ["酒店", "住宿", "宾馆", "房费"]):
            receipt.category = "lodging"
            continue
        if any(token in content for token in ["餐", "伙食", "餐饮", "餐费"]):
            receipt.category = "food"
            continue
        if any(
            token in content
            for token in ["地铁", "出租", "打车", "网约", "公交", "大巴", "市内交通"]
        ):
            receipt.category = "ground"
            continue
        if any(
            token in content
            for token in [
                "机票",
                "航班",
                "航空",
                "客票",
                "火车",
                "高铁",
                "动车",
                "铁路",
                "轮船",
                "船票",
                "交通",
            ]
        ):
            receipt.category = "transportation"
            continue
        receipt.category = "other"


def _format_travel_date(value: str) -> str:
    if not value:
        return ""
    try:
        return datetime.strptime(value.replace("/", "-"), "%Y-%m-%d").strftime(
            "%Y-%m-%d"
        )
    except ValueError:
        return ""


def _extract_transport_candidates_from_remark(raw_text: str) -> list[dict[str, str]]:
    candidates: list[dict[str, str]] = []
    if not raw_text:
        return candidates

    for match in _REMARK_SECTION_PATTERN.finditer(raw_text):
        remark_text = " ".join(match.group("content").split())
        if not remark_text:
            continue

        route_match = _TRAVEL_ROUTE_PATTERN.search(remark_text)
        seat_match = _SEAT_KEYWORD_PATTERN.search(remark_text)
        date_match = _TRAVEL_DATE_PATTERN.search(remark_text)
        flight_match = _FLIGHT_NO_PATTERN.search(remark_text)

        if not any([route_match, seat_match, date_match, flight_match]):
            continue

        candidate = {
            "date": _format_travel_date(
                date_match.group("date") if date_match else ""
            ),
            "from_location": route_match.group("from") if route_match else "",
            "to_location": route_match.group("to") if route_match else "",
            "seat_class": seat_match.group("seat") if seat_match else "",
            "transport_type": "飞机" if flight_match else "",
            "evidence": remark_text,
        }
        candidates.append(candidate)

    return candidates


def _should_override_receipt_date(
    receipt: ReceiptItem, candidate: dict[str, str]
) -> bool:
    if not candidate.get("date"):
        return False
    if not (candidate.get("from_location") and candidate.get("to_location")):
        return False
    description = (receipt.description or "").strip()
    if "代订" in description or "机票服务" in description or "机票" in description:
        return True
    return not receipt.date


def _fill_transport_receipt_from_candidate(
    receipt: ReceiptItem, candidate: dict[str, str]
) -> bool:
    changed = False
    if not receipt.transport_type and candidate.get("transport_type"):
        receipt.transport_type = candidate["transport_type"]
        changed = True
    if not receipt.from_location and candidate.get("from_location"):
        receipt.from_location = candidate["from_location"]
        changed = True
    if not receipt.to_location and candidate.get("to_location"):
        receipt.to_location = candidate["to_location"]
        changed = True
    if not receipt.seat_class and candidate.get("seat_class"):
        receipt.seat_class = candidate["seat_class"]
        changed = True
    if _should_override_receipt_date(receipt, candidate):
        if receipt.date != candidate["date"]:
            receipt.date = candidate["date"]
            changed = True
    return changed


def _enrich_transport_receipts_from_raw_text(item: StructuredOCR) -> None:
    candidates = _extract_transport_candidates_from_remark(
        item.normalized_text or item.raw_text
    )
    if not candidates:
        return

    candidate_index = 0
    for receipt in item.items:
        if candidate_index >= len(candidates):
            break
        if receipt.category != "transportation":
            continue
        if receipt.seat_class and receipt.from_location and receipt.to_location:
            continue

        candidate = candidates[candidate_index]
        if _fill_transport_receipt_from_candidate(receipt, candidate):
            logger.debug(
                "structured OCR fallback applied from remark: description={} date={} from={} to={} seat={} evidence={}",
                receipt.description,
                receipt.date,
                receipt.from_location,
                receipt.to_location,
                receipt.seat_class,
                candidate.get("evidence", ""),
            )
            candidate_index += 1


def _normalize_fields(item: StructuredOCR) -> None:
    def _first_positive_amount(*values: Decimal) -> Decimal:
        for value in values:
            amount = Decimal(str(value))
            if amount > 0:
                return amount
        return Decimal("0")

    for receipt in item.items:
        logger.debug(f"normalize start: receipt category={receipt.category} raw transport type={receipt.transport_type} seat class={receipt.seat_class}")
        receipt.transport_type = normalize_transport_type(receipt.transport_type)
        receipt.seat_class = normalize_seat_class(receipt.seat_class)
        logger.debug(f"normalize end: receipt category={receipt.category} new transport type={receipt.transport_type} seat class={receipt.seat_class}")

        if receipt.category != "lodging":
            # 非住宿票据强制清空住宿专属字段，避免下游误判。
            receipt.lodging_hotel_name = ""
            receipt.lodging_hotel_amount = Decimal("0")
            receipt.lodging_city_std = ""
            receipt.lodging_city_source = "none"
            receipt.lodging_city_confidence = 0.0
            receipt.lodging_city_evidence = ""
            receipt.lodging_invoice_date = ""
            receipt.lodging_checkin_date = ""
            receipt.lodging_checkout_date = ""
            receipt.lodging_date_source = "none"
            receipt.lodging_nights_source = "none"
            continue

        hotel_amount = Decimal(str(receipt.lodging_hotel_amount))
        if hotel_amount <= 0:
            hotel_amount = _first_positive_amount(
                receipt.total_amount, receipt.amount, receipt.fare_amount
            )
            receipt.lodging_hotel_amount = hotel_amount

        if Decimal(str(receipt.total_amount)) <= 0 and hotel_amount > 0:
            receipt.total_amount = hotel_amount

        # 住宿日期统一收敛为 YYYY-MM-DD，时间轴节点只消费这些规范化日期。
        receipt.lodging_invoice_date = _to_iso_date(
            receipt.lodging_invoice_date or receipt.date
        )
        receipt.lodging_checkin_date = _to_iso_date(receipt.lodging_checkin_date)
        receipt.lodging_checkout_date = _to_iso_date(receipt.lodging_checkout_date)
        if not receipt.date and receipt.lodging_invoice_date:
            receipt.date = receipt.lodging_invoice_date

        date_source = (receipt.lodging_date_source or "").strip()
        if date_source not in _VALID_DATE_SOURCES:
            if receipt.lodging_checkin_date and receipt.lodging_checkout_date:
                date_source = "checkin_checkout"
            elif receipt.lodging_invoice_date:
                date_source = "invoice_date"
            else:
                date_source = "none"
        receipt.lodging_date_source = date_source

        # 住宿城市优先使用前置标准化字段，缺失时再由 OCR 已提取文本兜底推断一次。
        city_std = _canonical_city_name(receipt.lodging_city_std)
        city_source = (receipt.lodging_city_source or "").strip()
        city_evidence = (receipt.lodging_city_evidence or "").strip()
        if not city_std and receipt.lodging_city:
            city_std = _canonical_city_name(receipt.lodging_city)
            city_source = "lodging_city"
            city_evidence = city_evidence or "normalized_from_lodging_city"
        if not city_std and receipt.lodging_hotel_name:
            city_std = _extract_city_from_text(receipt.lodging_hotel_name)
            if city_std:
                city_source = "hotel_name"
                city_evidence = city_evidence or "extracted_from_hotel_name"
        if not city_std and receipt.description:
            city_std = _extract_city_from_text(receipt.description)
            if city_std:
                city_source = "description"
                city_evidence = city_evidence or "extracted_from_description"
        if city_source not in _VALID_CITY_SOURCES:
            city_source = "none"
        if not city_std:
            city_source = "none"
            city_evidence = ""
        receipt.lodging_city_std = city_std
        receipt.lodging_city_source = city_source
        receipt.lodging_city_evidence = city_evidence

        confidence = float(receipt.lodging_city_confidence or 0.0)
        confidence = max(0.0, min(1.0, confidence))
        if city_std and confidence <= 0.0:
            confidence = 0.8
        if not city_std:
            confidence = 0.0
        receipt.lodging_city_confidence = confidence

        nights_source = (receipt.lodging_nights_source or "").strip()
        if receipt.lodging_nights > 0:
            if nights_source not in _VALID_NIGHTS_SOURCES:
                nights_source = "explicit"
        else:
            checkin_dt = _parse_datetime(receipt.lodging_checkin_date)
            checkout_dt = _parse_datetime(receipt.lodging_checkout_date)
            if checkin_dt is not None and checkout_dt is not None:
                nights = (checkout_dt.date() - checkin_dt.date()).days
                if nights > 0:
                    receipt.lodging_nights = nights
                    nights_source = "derived_from_dates"
            if receipt.lodging_nights <= 0:
                match = re.search(r"(\d+)\s*晚", receipt.description or "")
                if match:
                    receipt.lodging_nights = int(match.group(1))
                    nights_source = "description_regex"
            if receipt.lodging_nights <= 0:
                receipt.lodging_nights = 1
                nights_source = "default_1"
        if nights_source not in _VALID_NIGHTS_SOURCES:
            nights_source = "default_1"
        receipt.lodging_nights_source = nights_source


class OcrStructNode(AsyncNode):
    def __init__(self, executor: LLMExecutor):
        super().__init__()
        self.executor = executor

    async def prep_async(self, shared: dict[str, Any]) -> dict[str, Any]:
        return {
            "ocr_raw_input_text": shared.get("ocr_raw_input_text", ""),
            "ocr_struct_input_text": shared.get("ocr_struct_input_text", ""),
            "user_info": shared["user_info"],
        }

    async def exec_async(self, inputs: dict[str, Any]) -> StructuredOCR:
        user_info: UserInfo = inputs["user_info"]
        variables = {
            "OCR_TEXT": inputs["ocr_struct_input_text"],
            "USER_INFO": json.dumps(
                user_info.model_dump(mode="json"), ensure_ascii=False
            ),
        }
        return await self.executor.run("ocr_struct", variables, StructuredOCR)

    async def post_async(
        self, shared: dict[str, Any], prep_res: Any, exec_res: StructuredOCR
    ):
        exec_res.raw_text = shared.get("ocr_raw_input_text", "")
        exec_res.normalized_text = shared.get("ocr_struct_input_text", "")
        _normalize_category(exec_res)
        _enrich_transport_receipts_from_raw_text(exec_res)
        _normalize_fields(exec_res)
        shared["structured_ocr"] = exec_res

        for receipt in exec_res.items:
            logger.debug(f"structured OCR receipt: {receipt.model_dump()}")
