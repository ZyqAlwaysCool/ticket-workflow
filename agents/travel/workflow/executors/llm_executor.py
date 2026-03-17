'''
Description: 
Author: zyq
Date: 2026-02-24 16:59:05
LastEditors: zyq
LastEditTime: 2026-02-28 09:31:14
'''


from __future__ import annotations

import json
from pathlib import Path
from typing import Any, TypeVar

from loguru import logger
from pydantic import BaseModel
from pydantic_ai import Agent, ModelSettings
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.alibaba import AlibabaProvider

from core.config.config_center import get_app_config

OutputT = TypeVar("OutputT")


def _load_prompt_sections(path: Path) -> dict[str, str]:
    if not path.exists():
        raise FileNotFoundError(f"Prompt file not found: {path}")

    sections = {"system": "", "user": "", "output_schema": ""}
    current: str | None = None
    lines = path.read_text(encoding="utf-8").splitlines()
    for line in lines:
        header = line.strip().lower()
        if header == "# system":
            current = "system"
            continue
        if header == "# user":
            current = "user"
            continue
        if header == "# output_schema":
            current = "output_schema"
            continue
        if current:
            sections[current] += line + "\n"
    return {k: v.strip() for k, v in sections.items()}


def _render_template(text: str, variables: dict[str, Any]) -> str:
    rendered = text
    for key, value in variables.items():
        rendered = rendered.replace(f"{{{{{key}}}}}", str(value))
    return rendered


def _format_output_for_log(output: Any) -> str:
    if isinstance(output, BaseModel):
        return json.dumps(output.model_dump(mode="json"), ensure_ascii=False)
    if isinstance(output, list):
        serialized: list[Any] = []
        for item in output:
            if isinstance(item, BaseModel):
                serialized.append(item.model_dump(mode="json"))
            else:
                serialized.append(item)
        return json.dumps(serialized, ensure_ascii=False)
    if isinstance(output, dict):
        return json.dumps(output, ensure_ascii=False)
    return str(output)


class LLMExecutor:
    def __init__(self, prompt_dir: Path):
        self.prompt_dir = prompt_dir
        self.config = get_app_config()
        self.model = self._build_model()
        self.model_settings: ModelSettings = {
            "temperature": self.config.llm_temperature,
            "max_tokens": self.config.llm_max_tokens,
            "timeout": self.config.llm_timeout,
        }
        self.output_retries = self.config.llm_output_retries
        logger.info(
            f"init llm executor. model settings: {self.model_settings} output_retries={self.output_retries}"
        )

    def _build_model(self) -> OpenAIChatModel:
        provider = AlibabaProvider(
            api_key=self.config.llm_api_key,
            base_url=self.config.llm_base_url,
        )
        return OpenAIChatModel(self.config.llm_model, provider=provider)

    async def run(
        self,
        prompt_name: str,
        variables: dict[str, Any],
        output_type: type[OutputT],
    ) -> OutputT:
        prompt_path = self.prompt_dir / f"{prompt_name}.md"
        sections = _load_prompt_sections(prompt_path)
        system_prompt = _render_template(sections.get("system", ""), variables)
        user_prompt = _render_template(sections.get("user", ""), variables)

        agent = Agent(
            model=self.model,
            output_type=output_type,
            system_prompt=system_prompt,
            model_settings=self.model_settings,
            output_retries=self.output_retries,
        )
        result = await agent.run(user_prompt)
        logger.info(
            f"LLM prompt executed: {prompt_name} call model: {self.model.model_name}"
        )
        return result.output
