from dishka.integrations.fastapi import DishkaRoute
from fastapi import APIRouter

from risk_api.modules.auth.errors import SESSION_ERRORS
from risk_api.modules.graph.api import handler
from risk_api.modules.graph.api.schemas import (
    ResponseGetDatasetGraph,
    ResponseGetDatasetKnowledge,
    ResponseGetGraph,
)
from risk_api.modules.graph.errors import DATASET_GRAPH_ERRORS, NOT_FOUND_RESPONSE
from risk_api.shared.api.envelope import ApiEnvelope
from risk_api.shared.api.response import COMMON_ERROR_RESPONSES

router = APIRouter(route_class=DishkaRoute)
router.add_api_route(
    "/get",
    handler.get,
    methods=["POST"],
    response_model=ApiEnvelope[ResponseGetGraph],
    responses=COMMON_ERROR_RESPONSES | SESSION_ERRORS | NOT_FOUND_RESPONSE,
)

router.add_api_route(
    "/dataset",
    handler.get_dataset_graph,
    methods=["POST"],
    response_model=ApiEnvelope[ResponseGetDatasetGraph],
    responses=COMMON_ERROR_RESPONSES | SESSION_ERRORS | DATASET_GRAPH_ERRORS,
)

router.add_api_route(
    "/dataset-knowledge",
    handler.get_dataset_knowledge,
    methods=["POST"],
    response_model=ApiEnvelope[ResponseGetDatasetKnowledge],
    responses=COMMON_ERROR_RESPONSES | SESSION_ERRORS | DATASET_GRAPH_ERRORS,
)
