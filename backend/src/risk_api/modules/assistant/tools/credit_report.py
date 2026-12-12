"""Generate a turn attachment and expose only its download reference to Strands."""

import logging
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from strands import tool
from strands.types.tools import AgentTool

from risk_api.errors import AppError
from risk_api.modules.assistant.protocol.report import CreditReportReference
from risk_api.modules.chat.service import ChatService
from risk_api.modules.report.model import CreditReportFile
from risk_api.modules.report.repository import ReportRepository
from risk_api.modules.report.service import generate

logger = logging.getLogger(__name__)


def credit_report_tool(
    sessions: async_sessionmaker[AsyncSession], owner: str, turn_id: str, chat: ChatService
) -> AgentTool:
    def failure(code: str, message: str) -> dict:
        return {"status": "error", "content": [{"json": {"code": code, "message": message}}]}

    @tool
    async def generate_credit_report(
        prediction_id: str | None = None,
        dataset_id: str | None = None,
        model_id: str | None = None,
        company_id: str | None = None,
    ) -> dict:
        """Generate and attach a credit risk PDF for one saved prediction.

        For financial risk, pass ONLY prediction_id from predict_company_financial_risk.
        For graph risk, pass ONLY dataset_id, model_id and the original company_id from
        enterprise_risk_predict. Copy exact IDs. Never invent values, URLs or file paths.
        Success attaches a downloadable file to the current chat automatically.
        """
        try:
            if prediction_id and dataset_id is None and model_id is None and company_id is None:
                prediction = UUID(prediction_id)
            elif (
                prediction_id is None
                and dataset_id
                and model_id
                and company_id
                and company_id.strip()
                and len(company_id) <= 512
            ):
                prediction = None
                dataset, model = UUID(dataset_id), UUID(model_id)
            else:
                raise ValueError
        except (ValueError, AttributeError, TypeError):
            return failure(
                "REPORT_INPUT_INVALID",
                "请复制财务预测的 predictionId，或图模型预测的 datasetId、modelId 和企业原始 ID。",
            )

        try:
            async with sessions() as session:
                repository = ReportRepository(session)
                if prediction is not None:
                    report = await repository.financial(owner, str(prediction))
                else:
                    assert company_id is not None
                    report = await repository.graph(owner, str(dataset), str(model), company_id)
                filename, pdf, used_model = await generate(report, chat)
                reference = CreditReportReference(
                    reportId=uuid4(),
                    company=report.company,
                    category=report.kind,
                    filename=filename,
                    sizeBytes=len(pdf),
                    modelCommentary=used_model,
                    predictionId=prediction,
                )
                await repository.save(
                    owner,
                    CreditReportFile(
                        id=reference.reportId,
                        turn_id=turn_id,
                        filename=filename,
                        pdf=pdf,
                        model_commentary=used_model,
                    ),
                )
            return {"status": "success", "content": [{"json": reference.model_dump(mode="json")}]}
        except AppError as error:
            return failure(error.code, error.message)
        except Exception as error:
            logger.error("report.tool_failed", extra={"error_type": type(error).__name__})
            return failure("REPORT_GENERATION_FAILED", "信用报告生成失败，请稍后重试。")

    return generate_credit_report
