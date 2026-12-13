import logging
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from strands import tool
from strands.types.tools import AgentTool

from risk_api.errors import AppError
from risk_api.modules.assistant.tools.credit_indicators import field_mapping, observations
from risk_api.modules.credit_indicators.calculation import INDICATORS
from risk_api.modules.credit_report.observed import observed_report
from risk_api.modules.credit_report.report import analyze_demo, build_html
from risk_api.modules.decision.model import FinancialPrediction
from risk_api.modules.decision.repository import DecisionRepository
from risk_api.modules.graph.dataset_service import DatasetGraphService
from risk_api.modules.modeling.service import ModelingStorage

logger = logging.getLogger(__name__)
DOWNLOAD_TTL = 1_800


def credit_report_tools(
    owner: str, storage: ModelingStorage,
    sessions: async_sessionmaker[AsyncSession] | None = None,
) -> list[AgentTool]:
    async def publish(report: dict, prefix: str) -> dict:
        filename = f"{prefix}-{uuid4()}.html"
        key = f"credit-reports/{owner}/{filename}"
        await storage.client.upload_bytes(
            key, build_html(report), content_type="text/html; charset=utf-8",
        )
        ticket = await storage.client.presign_get(key, expires_in=DOWNLOAD_TTL)
        return {"filename": filename, "downloadUrl": ticket.url, "expiresInSeconds": DOWNLOAD_TTL}

    @tool
    async def credit_report_requirements() -> dict:
        """Describe the credit report indicators and graph inputs before data is available."""
        return {"status": "success", "content": [{"json": {
            "indicators": [
                {"id": item.key, "name": item.label, "formula": item.formula,
                 "inputs": item.inputs, "unit": item.unit}
                for item in INDICATORS
            ],
            "graphInputs": {
                "entities": ["企业", "股东", "集团", "交易对手", "担保人", "抵押物", "信用事件"],
                "relations": ["持股", "控制", "销售", "采购", "担保", "借款", "涉及事件"],
                "relationFields": ["起点", "终点", "类型", "生效时间", "可获知时间", "来源"],
            },
            "limitInputs": ["资金需求上限", "偿债能力上限", "贷款方政策上限"],
        }}]}

    @tool
    async def generate_demo_credit_report() -> dict:
        """Generate a printable enterprise credit report using an explicitly fictional case.

        Use only for an explicitly requested simulation or demonstration. Never use this
        to answer a question about a named real company. The fixed case includes company
        relationships, financial statements, events, external indicators and loan policy.
        Preserve the simulated-data label, sources and scenario assumptions. Summarize
        the six assessment sections and give the exact downloadUrl as a Markdown link.
        The browser can save the downloaded HTML report as PDF using Print.
        """
        try:
            report = analyze_demo()
            return {"status": "success", "content": [{"json": {
                **report, **await publish(report, "demo-credit-report"),
            }}]}
        except Exception as error:
            logger.warning("credit_report.demo_failed", extra={"cause": type(error).__name__})
            return {"status": "error", "content": [{"json": {
                "code": "CREDIT_REPORT_DEMO_FAILED",
                "message": "模拟信用报告生成失败，请稍后重试。",
            }}]}

    @tool
    async def generate_workbench_credit_report(
        dataset_id: str, record_id: str, mapping: dict[str, str] | None = None,
    ) -> dict:
        """Build a report for one exact observation in the current account's workbench.

        Resolve dataset and record IDs with existing workbench tools. A record ID is
        the imported observation key, which can differ from the company number.
        Uses existing indicators, optional same-snapshot graph and saved same-record
        financial prediction. Returns a download link and explicitly flags missing inputs.
        """
        if sessions is None:
            raise RuntimeError("Workbench access unavailable")
        try:
            identity = str(UUID(dataset_id))
            resolved = field_mapping(mapping)
            if not record_id.strip() or len(record_id) > 512:
                raise ValueError("Invalid record ID")
            async with sessions() as session:
                dataset, _ = await DecisionRepository(session).source(owner, identity)
                record = await session.scalar(observations(identity, None, None, record_id))
                if record is None:
                    raise AppError(404, "CREDIT_REPORT_RECORD_MISSING", "找不到指定的企业观测。")
                model = FinancialPrediction
                prediction = await session.scalar(select(model).where(
                    model.owner_id == owner, model.dataset_id == identity,
                    model.source["recordId"].astext == record_id,
                ).order_by(model.created_at.desc(), model.id).limit(1))
                dataset_name = dataset.name
            async with sessions() as session:
                try:
                    graph = await DatasetGraphService(session).get(owner, identity, record_id, 1)
                except AppError:
                    graph = None
            report = observed_report(dataset_name, record, resolved, graph, prediction)
            return {"status": "success", "content": [{"json": {
                **await publish(report, "workbench-credit-report"), "company": report["company"],
                "decisionStatus": report["decisionStatus"], "sections": report["sections"],
                "metricCount": len(report["metrics"]),
            }}]}
        except ValueError:
            code, message = "CREDIT_REPORT_INVALID", "请核对数据集、观测 ID 和字段映射。"
        except AppError as error:
            code, message = error.code, error.message
        except Exception as error:
            logger.warning("credit_report.workbench_failed", extra={"cause": type(error).__name__})
            code, message = "CREDIT_REPORT_FAILED", "工作台报告生成失败，请稍后重试。"
        return {"status": "error", "content": [{"json": {"code": code, "message": message}}]}

    tools: list[AgentTool] = [credit_report_requirements, generate_demo_credit_report]
    if sessions is not None:
        tools.append(generate_workbench_credit_report)
    return tools
