from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from risk_api.errors import AppError
from risk_api.modules.assistant.model import ConversationRecord, TurnRecord
from risk_api.modules.decision.repository import DecisionRepository
from risk_api.modules.modeling.repository import ModelingRepository
from risk_api.modules.modeling.workbench_model import EnterprisePrediction, EnterpriseRecord
from risk_api.modules.report.facts import Report, financial_report, graph_report, label
from risk_api.modules.report.model import CreditReportFile


def missing() -> AppError:
    return AppError(404, "REPORT_SOURCE_NOT_FOUND", "找不到当前账号的企业预测记录。")


class ReportRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    @staticmethod
    def owned_turns(owner: str):
        return (
            select(TurnRecord.id)
            .join(ConversationRecord)
            .where(ConversationRecord.owner_id == owner)
        )

    async def save(self, owner: str, file: CreditReportFile) -> None:
        async with self.session.begin():
            turn = await self.session.scalar(
                self.owned_turns(owner)
                .where(
                    TurnRecord.id == file.turn_id,
                    TurnRecord.status == "running",
                    TurnRecord.lease_until > func.clock_timestamp(),
                )
                .with_for_update(of=TurnRecord)
            )
            if turn is None:
                raise missing()
            self.session.add(file)

    async def download(self, owner: str, report_id: UUID) -> tuple[str, bytes, bool]:
        async with self.session.begin():
            file = await self.session.scalar(
                select(CreditReportFile).where(
                    CreditReportFile.id == report_id,
                    CreditReportFile.turn_id.in_(self.owned_turns(owner)),
                )
            )
            if file is None:
                raise missing()
            return file.filename, file.pdf, file.model_commentary

    async def financial(self, owner: str, prediction_id: str) -> Report:
        async with self.session.begin():
            row = await DecisionRepository(self.session).prediction(owner, identity=prediction_id)
            if row is None or row.source.get("kind") != "company":
                raise missing()
            return financial_report(row)

    async def graph(self, owner: str, dataset_id: str, model_id: str, company_id: str) -> Report:
        async with self.session.begin():
            models = ModelingRepository(self.session)
            await models.dataset(owner, dataset_id)
            version = await models.version(owner, model_id)
            run = await models.run(owner, version.run_id)
            if run.dataset_id != dataset_id:
                raise missing()
            row = await self.session.get(EnterprisePrediction, (model_id, company_id))
            if row is None or row.dataset_id != dataset_id:
                raise missing()
            record = EnterpriseRecord
            company = await self.session.scalar(
                select(record).where(
                    record.dataset_id == dataset_id,
                    record.kind == "company",
                    record.node_id == company_id,
                )
            )
            if company is None:
                raise missing()
            records = await self.session.scalars(
                select(record)
                .where(
                    record.dataset_id == dataset_id,
                    record.snapshot == company.snapshot,
                    record.kind.in_(["edge", "hyperedge", "event"]),
                    or_(
                        record.source == company_id,
                        record.target == company_id,
                        record.members.contains([company_id]),
                    ),
                )
                .order_by(record.sequence)
                .limit(8)
            )
            kinds = {"edge": "关联", "hyperedge": "共同关系", "event": "事件"}
            relations = [
                (
                    kinds[r.kind],
                    label(r.source or f"{len(r.members)} 个成员", 48),
                    label(r.target or r.data.get("kind") or r.data.get("relation"), 48),
                )
                for r in records
            ]
            return graph_report(row, version, company.data.get("name"), relations)
