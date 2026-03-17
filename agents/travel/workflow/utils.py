'''
Description: 
Author: zyq
Date: 2026-02-25 12:11:32
LastEditors: zyq
LastEditTime: 2026-03-09 17:45:00
'''


from __future__ import annotations

from typing import Iterable

from agents.travel.schemas import TravelReviewRule

AIR_ECONOMY_SEAT_CODES = {"B", "H", "K", "L", "M", "Q", "T", "Y"}
AIR_FIRST_CLASS_SEAT_CODES = {"A", "F"}
AIR_ECONOMY_SEAT_LABELS = {f"{code}舱" for code in AIR_ECONOMY_SEAT_CODES}
AIR_FIRST_CLASS_SEAT_LABELS = {f"{code}舱" for code in AIR_FIRST_CLASS_SEAT_CODES}


def format_rules_md(review_rules: Iterable[str | TravelReviewRule]) -> str:
    rules = list(review_rules)
    if not rules:
        return ""
    sections: list[str] = []
    for index, rule in enumerate(rules, start=1):
        content = rule.rule_content if isinstance(rule, TravelReviewRule) else str(rule)
        if not content:
            continue
        sections.append(f"## 审查规则 {index}\n{content}")
    return "\n\n".join(sections)


def normalize_transport_type(value: str) -> str:
    if not value:
        return ""
    raw = value.strip().lower()
    if any(token in raw for token in ["air", "flight", "航空", "航班", "机票", "飞机"]):
        return "飞机"
    if any(
        token in raw for token in ["rail", "railway", "铁路", "火车", "列车", "车次"]
    ):
        if "高铁" in raw or "动车" in raw:
            return "高铁"
        return "火车"
    if any(token in raw for token in ["高铁", "动车"]):
        return "高铁"
    if any(token in raw for token in ["metro", "subway", "地铁"]):
        return "地铁"
    if any(token in raw for token in ["轮船", "船票", "船"]):
        return "轮船"
    if any(
        token in raw
        for token in ["公交", "大巴", "客车", "出租", "打车", "网约", "汽车"]
    ):
        return "汽车"
    return value.strip()


def normalize_seat_class(value: str) -> str:
    if not value:
        return ""
    seat = value.strip()
    upper_seat = seat.upper()
    if upper_seat in AIR_ECONOMY_SEAT_CODES or seat in AIR_ECONOMY_SEAT_LABELS:
        return "经济舱"
    if upper_seat in AIR_FIRST_CLASS_SEAT_CODES or seat in AIR_FIRST_CLASS_SEAT_LABELS:
        return "头等舱"
    if "经济" in seat:
        return "经济舱"
    if "公务" in seat or "商务" in seat:
        return "商务舱"
    if "头等" in seat:
        return "头等舱"
    if "一等软座" in seat:
        return "一等软座"
    if "二等软座" in seat:
        return "二等软座"
    if "商务座" in seat:
        return "商务座"
    if "特等" in seat:
        return "特等座"
    if "一等" in seat:
        return "一等座"
    if "二等" in seat:
        return "二等座"
    if "硬卧" in seat:
        return "硬卧"
    if "软卧" in seat:
        return "软卧"
    if "硬座" in seat:
        return "硬座"
    if "软座" in seat:
        return "软座"
    if "无座" in seat:
        return "无座"
    return seat
