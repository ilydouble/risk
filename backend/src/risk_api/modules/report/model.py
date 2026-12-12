from uuid import UUID

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from risk_api.shared.db import Base


class CreditReportFile(Base):
    __tablename__ = "assistant_credit_reports"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    turn_id: Mapped[str] = mapped_column(
        ForeignKey("assistant_turns.id", ondelete="CASCADE"), index=True
    )
    filename: Mapped[str] = mapped_column(String(64))
    pdf: Mapped[bytes]
    model_commentary: Mapped[bool]
