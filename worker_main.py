'''
Description: worker启动入口
Author: zyq
Date: 2026-02-10 10:34:28
LastEditors: zyq
LastEditTime: 2026-02-28 09:30:04
'''

from __future__ import annotations

import asyncio

from loguru import logger

from core.logging import setup_logger
from core.tasks.worker_manager import get_worker_manager, setup_signal_handlers


async def main() -> None:
    setup_logger(file_suffix="worker")
    worker_manager = get_worker_manager()
    setup_signal_handlers(worker_manager)

    started = await worker_manager.start_worker()
    if not started:
        logger.error("Worker failed to start")
        return

    if worker_manager.worker_task:
        try:
            await worker_manager.worker_task
        except asyncio.CancelledError:
            logger.info("Worker task cancelled")


if __name__ == "__main__":
    asyncio.run(main())
