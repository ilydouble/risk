from base64 import b64encode

from dishka.integrations.fastapi import FromDishka
from fastapi import Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from risk_api.modules.auth.api.handler import authorize_request
from risk_api.modules.auth.service import AuthService
from risk_api.modules.chat.service import ChatService
from risk_api.modules.report.api.schemas import RequestCreditReport, ResponseCreditReport
from risk_api.modules.report.repository import ReportRepository
from risk_api.modules.report.service import generate
from risk_api.shared.api.envelope import ApiEnvelope
from risk_api.shared.api.response import success_response


async def credit_report(
    body: RequestCreditReport,
    request: Request,
    response: Response,
    auth: FromDishka[AuthService],
    session: FromDishka[AsyncSession],
    chat: FromDishka[ChatService],
) -> ApiEnvelope[ResponseCreditReport]:
    owner = (await authorize_request(request, auth))["user_id"]
    repository = ReportRepository(session)
    source = body.source
    if source.kind == "saved":
        filename, content, used_model = await repository.download(owner, source.reportId)
    else:
        if source.kind == "financial":
            report = await repository.financial(owner, str(source.predictionId))
        else:
            report = await repository.graph(
                owner, str(source.datasetId), str(source.modelId), source.companyId
            )
        filename, content, used_model = await generate(report, chat)
    response.headers["Cache-Control"] = "no-store"
    return success_response(
        ResponseCreditReport(
            filename=filename,
            pdfBase64=b64encode(content).decode("ascii"),
            modelCommentary=used_model,
        )
    )
