'''
Description: 服务启动入口
Author: zyq
Date: 2026-02-09 17:49:58
LastEditors: zyq
LastEditTime: 2026-02-28 09:29:48
'''

from fastapi import FastAPI
import uvicorn

from core.config.config_center import ConfigValidationError, get_app_config
from core.exceptions.exceptions import global_exception_handler
from core.logging import setup_logger
from core.middleware import RequestTraceMiddleware


def create_app() -> FastAPI:
    config = get_app_config()
    setup_logger()
    from app.api import api_router
    from core.auth.auth_router import auth_router, set_auth_service
    from core.auth.auth_service import AuthService
    from core.auth.user_storage import AuthUserStorage
    from core.storage.mongo_storage import MongoStorage

    app = FastAPI(title="ticket-workflow")
    app.add_middleware(RequestTraceMiddleware)
    app.include_router(api_router)
    if config.auth_enabled:
        if not config.auth_secret_key:
            raise ConfigValidationError(
                "AUTH_SECRET_KEY is required when AUTH_ENABLED is true."
            )
        auth_service = AuthService(
            config.auth_secret_key, config.auth_token_expire_hours
        )
        auth_storage = AuthUserStorage(
            MongoStorage(
                db_name=config.TICKET_WORKFLOW_MONGO_DATABASE,
                collection_name="auth_users",
            )
        )
        auth_service.set_user_storage(auth_storage)
        app.state.auth_service = auth_service
        set_auth_service(auth_service)
        app.include_router(auth_router)
    app.add_exception_handler(Exception, global_exception_handler)
    return app


app = create_app()


if __name__ == "__main__":
    config = get_app_config()
    uvicorn.run(
        app,
        host=config.server_host,
        port=config.server_port,
        log_level=config.log_level.lower(),
        reload=False,
    )
