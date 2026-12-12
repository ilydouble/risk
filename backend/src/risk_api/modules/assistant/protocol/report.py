from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class CreditReportReference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reportId: UUID
    company: str
    category: str
    filename: str
    sizeBytes: int = Field(gt=0)
    modelCommentary: bool
    predictionId: UUID | None = None
