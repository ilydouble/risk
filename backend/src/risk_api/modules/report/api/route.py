from typing import Literal

from dishka.integrations.fastapi import DishkaRoute
from fastapi import APIRouter

from risk_api.modules.auth.errors import SESSION_ERRORS
from risk_api.modules.report.api.handler import credit_report
from risk_api.modules.report.api.schemas import ResponseCreditReport
from risk_api.shared.api.envelope import ApiEnvelope, ErrorEnvelope
from risk_api.shared.api.response import COMMON_ERROR_RESPONSES

router = APIRouter(route_class=DishkaRoute)
router.add_api_route(
    "/credit",
    credit_report,
    methods=["POST"],
    response_model=ApiEnvelope[ResponseCreditReport],
    responses=COMMON_ERROR_RESPONSES
    | SESSION_ERRORS
    | {
        404: {
            "model": ErrorEnvelope[
                Literal[404], Literal["REPORT_SOURCE_NOT_FOUND", "MODELING_RESOURCE_NOT_FOUND"]
            ]
        },
    },
)
