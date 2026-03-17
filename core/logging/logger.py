'''
Description: 日志配置
Author: zyq
Date: 2026-02-09 10:03:36
LastEditors: zyq
LastEditTime: 2026-02-28 09:23:34
'''

from pathlib import Path
import sys

from loguru import logger

from core.config.config_center import get_app_config

from .context import get_task_id


def _inject_task_id(record: dict) -> None:
    record["extra"].setdefault("task_id", get_task_id())


def setup_logger(custom_dir: str | None = None, file_suffix: str | None = None) -> None:
    """
    并按"每天一个独立文件"输出日志。
    custom_dir: 业务代码可选传入日志目录
    """
    app_config = get_app_config()
    log_dir = Path(custom_dir or app_config.log_dir).expanduser()
    log_dir.mkdir(parents=True, exist_ok=True)

    level = app_config.log_level
    suffix = f"-{file_suffix}" if file_suffix else ""
    file_name = f"{{time:YYYY-MM-DD}}{suffix}.log"
    retention = "30 days"
    compression = "zip"
    fmt = (
        "<green>{time:YYYY-MM-DD HH:mm:ss}</green> | "
        "<level>{level: <8}</level> | "
        "<magenta>task_id={extra[task_id]}</magenta> | "
        "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - "
        "<level>{message}</level>"
    )

    # 移除 loguru 默认 handler，再添加自定义 handler
    logger.remove()
    logger.configure(patcher=_inject_task_id)
    logger.add(
        log_dir / file_name,
        level=level,
        rotation="00:00",  # 每天 0 点切分
        retention=retention,
        compression=compression,
        encoding="utf-8",
        enqueue=True,  # 异步写，线程安全
        format=fmt,
    )
    logger.add(sys.stdout, level=level, format=fmt)
    logger.info("Logger initialized")
