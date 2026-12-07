"""招中标服务入口：业务数据只读源库；自己的库 tender_db 只放统计表、调度和出站审计。"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from platform_common.errors import register_exception_handlers
from platform_common.health import build_health_router
from platform_common.logging_setup import get_logger, setup_logging
from platform_common.request_context import RequestIdMiddleware

from app.api.routes import router
from app.api.scheduled_jobs import router as scheduler_router
from app.api.security import get_authz_client
from app.application import statistics
from app.application.audit_emit import close_emitter, outbox_loop
from app.application.counts import get_count, get_totals, shutdown_executors
from app.core.audit import close_audit_client
from app.core.config import get_settings
from app.core.database import SessionLocal, check_database_ready, engine
from app.core.source import check_source_ready, clear_pool
from app.domain.queries import ListQuery

settings = get_settings()
setup_logging(settings.service_name, level=settings.log_level, json_output=settings.environment != "development")
logger = get_logger(__name__)


async def warm_totals() -> None:
    # 后台预热与刷新总量、列表基准无条件计数和统计表还没有的最近几天；都只提交到各自的线程池，不阻塞事件循环。
    while True:
        try:
            get_totals()
            for kind in ("purchaser", "winbid"):
                for status in ("all", "1", "0"):
                    get_count(kind, ListQuery(project_status=status))
        except Exception:  # 后台预热循环边界：单次异常仅记录日志，避免永久终止预热
            logger.exception("tender_warm_totals_failed")
        try:
            async with SessionLocal() as session:
                await statistics.warm_recent(session)
        except Exception:  # 同上；统计预热失败不影响总量预热
            logger.exception("tender_warm_statistics_failed")
        await asyncio.sleep(60)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    stop = asyncio.Event()
    outbox = asyncio.create_task(outbox_loop(stop, settings))
    task = asyncio.create_task(warm_totals()) if settings.mysql_host else None
    try:
        yield
    finally:
        stop.set()
        for running in (task, outbox):
            if running is not None:
                running.cancel()
        with suppress(asyncio.CancelledError):
            await asyncio.gather(*(t for t in (task, outbox) if t is not None), return_exceptions=True)
        shutdown_executors()
        statistics.shutdown()
        clear_pool()
        await close_audit_client()
        await close_emitter()
        await get_authz_client(settings).aclose()
        await engine.dispose()


def create_app() -> FastAPI:
    app = FastAPI(
        title="tender-service",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if settings.environment != "production" else None,
        openapi_url="/openapi.json" if settings.environment != "production" else None,
        redoc_url=None,
    )
    app.add_middleware(RequestIdMiddleware)
    register_exception_handlers(app)
    app.include_router(build_health_router({"database": check_database_ready, "source": check_source_ready}))
    app.include_router(router)
    app.include_router(scheduler_router)
    return app


app = create_app()
