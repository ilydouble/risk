import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from dishka import make_async_container
from dishka.integrations.fastapi import FastapiProvider, setup_dishka
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from risk_api.dependencies import InfrastructureProvider
from risk_api.errors import register_error_handlers
from risk_api.modules.assistant.api.route import router as assistant_router
from risk_api.modules.assistant.service import AssistantService
from risk_api.modules.auth.api.route import router as auth_router
from risk_api.modules.chat.api.route import router as chat_router
from risk_api.modules.company.api.route import router as company_router
from risk_api.modules.data_qa.api.route import router as data_qa_router
from risk_api.modules.decision.api.route import router as decision_router
from risk_api.modules.document.api.route import router as document_router
from risk_api.modules.graph.api.route import router as graph_router
from risk_api.modules.modeling.api.route import router as modeling_router
from risk_api.modules.modeling.client import ModelClient
from risk_api.modules.modeling.dispatch import dispatch_loop
from risk_api.modules.modeling.enterprise_sync import enterprise_sync_loop
from risk_api.modules.overview.api.route import router as overview_router
from risk_api.modules.report.api.route import router as report_router
from risk_api.modules.score.api.route import router as score_router
from risk_api.shared.api.middleware import request_policy
from risk_api.shared.config import settings
from risk_api.shared.db import session_factory
from risk_api.shared.logging import configure_logging

logger = logging.getLogger("risk_api.http")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    dispatcher = None
    enterprise_sync = None
    assistant_maintenance = None
    try:
        configure_logging(settings.log_level, output_format=settings.log_format)
        client = await app.state.dishka_container.get(ModelClient)
        dispatcher = asyncio.create_task(dispatch_loop(session_factory, client))
        enterprise_sync = asyncio.create_task(enterprise_sync_loop(app.state.dishka_container))
        assistant = await app.state.dishka_container.get(AssistantService)
        assistant_maintenance = asyncio.create_task(assistant.maintain())
        logger.info("backend.started")
        yield
    finally:
        if assistant_maintenance:
            assistant_maintenance.cancel()
            await asyncio.gather(assistant_maintenance, return_exceptions=True)
        if dispatcher:
            dispatcher.cancel()
            await asyncio.gather(dispatcher, return_exceptions=True)
        if enterprise_sync:
            enterprise_sync.cancel()
            await asyncio.gather(enterprise_sync, return_exceptions=True)
        await app.state.dishka_container.close()
        logger.info("backend.stopped")


def create_app() -> FastAPI:
    container = make_async_container(InfrastructureProvider(), FastapiProvider())
    app = FastAPI(title="Risk Workbench API", version="0.1.0", lifespan=lifespan)
    setup_dishka(container=container, app=app)
    register_error_handlers(app)
    app.middleware("http")(request_policy)

    @app.get("/health/live", include_in_schema=False)
    async def live() -> JSONResponse:
        return JSONResponse({"status": "ok"})

    app.include_router(assistant_router, prefix="/api/v1/assistant", tags=["assistant"])
    app.include_router(auth_router, prefix="/api/v1/auth", tags=["auth"])
    app.include_router(data_qa_router, prefix="/api/v1/data-qa", tags=["data-qa"])
    app.include_router(chat_router, prefix="/api/v1/chat", tags=["chat"])
    app.include_router(company_router, prefix="/api/v1/company", tags=["company"])
    app.include_router(graph_router, prefix="/api/v1/graph", tags=["graph"])
    app.include_router(report_router, prefix="/api/v1/report", tags=["report"])
    app.include_router(score_router, prefix="/api/v1/score", tags=["score"])
    app.include_router(document_router, prefix="/api/v1/document", tags=["document"])
    app.include_router(modeling_router, prefix="/api/v1/modeling", tags=["modeling"])
    app.include_router(overview_router, prefix="/api/v1/overview", tags=["overview"])
    app.include_router(decision_router, prefix="/api/v1/decision", tags=["decision"])
    return app
