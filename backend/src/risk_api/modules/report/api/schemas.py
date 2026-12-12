from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class FinancialSourceRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["financial"]
    predictionId: UUID


class GraphSourceRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["graph"]
    datasetId: UUID
    modelId: UUID
    companyId: str = Field(min_length=1, max_length=512)


class SavedReportRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["saved"]
    reportId: UUID


class RequestCreditReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: FinancialSourceRef | GraphSourceRef | SavedReportRef = Field(discriminator="kind")


class ResponseCreditReport(BaseModel):
    filename: str
    pdfBase64: str
    modelCommentary: bool
