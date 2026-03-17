'''
Description: 规则分流
Author: zyq
Date: 2026-02-26 16:01:54
LastEditors: zyq
LastEditTime: 2026-02-27 08:43:02
'''

from __future__ import annotations

from typing import Any

from loguru import logger
from pocketflow import AsyncNode

from agents.travel.schemas import TravelReviewRule, TravelRevieRuleType


class RuleRouteNode(AsyncNode):
    async def prep_async(self, shared: dict[str, Any]) -> list[TravelReviewRule]:
        return shared.get("review_rules", [])

    async def exec_async(
        self, inputs: list[TravelReviewRule]
    ) -> dict[str, list[TravelReviewRule]]:
        ticket_rules: list[TravelReviewRule] = []
        allowance_rules: list[TravelReviewRule] = []
        other_rules: list[TravelReviewRule] = []

        for rule in inputs:
            if rule.rule_type == TravelRevieRuleType.Ticket:
                ticket_rules.append(rule)
                continue
            if rule.rule_type == TravelRevieRuleType.Allowance:
                allowance_rules.append(rule)
                continue
            other_rules.append(rule)

        logger.info(
            "Rule route done: ticket_rules={} allowance_rules={} other_rules={}",
            len(ticket_rules),
            len(allowance_rules),
            len(other_rules),
        )
        return {
            "ticket_rules": ticket_rules,
            "allowance_rules": allowance_rules,
            "other_rules": other_rules,
        }

    async def post_async(
        self, shared: dict[str, Any], prep_res: Any, exec_res: dict[str, list[TravelReviewRule]]
    ) -> None:
        shared.update(exec_res)
        logger.debug(
            "Rule route summary: ticket_rules={} allowance_rules={} other_rules={}",
            len(exec_res.get("ticket_rules", [])),
            len(exec_res.get("allowance_rules", [])),
            len(exec_res.get("other_rules", [])),
        )
