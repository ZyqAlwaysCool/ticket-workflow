'''
Description: ocr预处理节点
Author: zyq
Date: 2026-03-10 10:06:27
LastEditors: zyq
LastEditTime: 2026-03-10 10:32:22
'''


from __future__ import annotations

import asyncio
from typing import Any

from loguru import logger
from pocketflow import AsyncNode

from agents.travel.schemas import OcrPreprocessResult
from agents.travel.workflow.executors.llm_executor import LLMExecutor


def join_raw_ocr_ticket_text(ocr_results: list[str]) -> str:
    sections: list[str] = []
    for index, item in enumerate(ocr_results, start=1):
        body = (item or "").strip()
        sections.append(f"## 票据{index}\n{body}")
    return "\n\n".join(sections).strip()


def join_preprocessed_ticket_blocks(ocr_results: list[str]) -> str:
    sections: list[str] = []
    for index, item in enumerate(ocr_results, start=1):
        body = (item or "").strip()
        sections.append(
            f"===== 票据{index} 开始 =====\n{body}\n===== 票据{index} 结束 ====="
        )
    return "\n\n".join(sections).strip()


class OcrPreprocessNode(AsyncNode):
    def __init__(self, executor: LLMExecutor):
        super().__init__()
        self.executor = executor

    async def prep_async(self, shared: dict[str, Any]) -> dict[str, Any]:
        return {
            "ocr_result": list(shared.get("ocr_result", [])),
            "enabled_ocr_preprocess": bool(
                shared.get("enabled_ocr_preprocess", False)
            ),
        }

    async def _preprocess_one(self, ticket_index: int, raw_text: str) -> str:
        variables = {
            "TICKET_INDEX": ticket_index,
            "OCR_TEXT": raw_text,
        }
        result = await self.executor.run(
            "ocr_preprocess", variables, OcrPreprocessResult
        )
        normalized_text = (result.normalized_text or "").strip()
        if normalized_text:
            return normalized_text
        return raw_text.strip()

    async def exec_async(self, inputs: dict[str, Any]) -> dict[str, Any]:
        raw_results: list[str] = list(inputs.get("ocr_result", []))
        enabled_ocr_preprocess = bool(inputs.get("enabled_ocr_preprocess", False))

        if enabled_ocr_preprocess:
            preprocessed_results = await asyncio.gather(
                *[
                    self._preprocess_one(index, raw_text)
                    for index, raw_text in enumerate(raw_results, start=1)
                ]
            )
        else:
            preprocessed_results = list(raw_results)

        return {
            "ocr_raw_results": raw_results,
            "ocr_preprocessed_results": preprocessed_results,
            "ocr_raw_input_text": join_raw_ocr_ticket_text(raw_results),
            "ocr_struct_input_text": (
                join_preprocessed_ticket_blocks(preprocessed_results)
                if enabled_ocr_preprocess
                else join_raw_ocr_ticket_text(preprocessed_results)
            ),
            "enabled_ocr_preprocess": enabled_ocr_preprocess,
        }

    async def post_async(
        self, shared: dict[str, Any], prep_res: Any, exec_res: dict[str, Any]
    ) -> None:
        shared.update(exec_res)
        if exec_res.get("enabled_ocr_preprocess"):
            logger.info("ocr preprocess done")
            logger.info(f"processed_result={exec_res.get('ocr_struct_input_text', [])}")
        else:
            logger.info("ocr preprocess skipped")
