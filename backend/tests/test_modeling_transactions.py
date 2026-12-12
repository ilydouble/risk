"""Business ownership and delivery contracts against an isolated PostgreSQL schema."""

import asyncio
import os
from copy import deepcopy
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from risk_api.errors import AppError
from risk_api.modules.auth.model import User
from risk_api.modules.modeling.dispatch import deliver_one
from risk_api.modules.modeling.repository import ModelingRepository
from risk_api.modules.modeling.service import ModelingService, ModelingStorage
from risk_api.modules.modeling.workbench_model import (
    Dataset,
    Dispatch,
    EnterpriseImport,
    EnterprisePrediction,
    EnterpriseRecord,
    ModelVersion,
    Run,
)
from risk_api.modules.report.repository import ReportRepository


class Remote:
    def __init__(self):
        self.calls = []
        self.available = False
        self.target_count = 4000
        self.prediction = None

    async def call(self, action, body, request_id=""):
        self.calls.append((action, body, request_id))
        if action == "models/configuration":
            requested = body["parameters"]
            count = requested.get("dataset", {}).get("target_count", self.target_count)
            if isinstance(count, bool) or not isinstance(count, int) or not 6 <= count <= 20000:
                raise AppError(422, "EXECUTION_PARAMETERS_INVALID", "invalid target_count")
            return {
                "configVersion": 1,
                "schemaDigest": "a" * 64,
                "dataset": {"id": "smesd", "version": "v5"},
                "adapter": {"id": "smesd", "version": "1"},
                "parameterSchema": {},
                "uiSchema": {},
                "defaultParameters": {
                    "epochs": 2,
                    "algorithm": "riskgnn-plus",
                    "dataset": {"target_count": self.target_count},
                },
                "requestedParameters": deepcopy(requested),
                "resolvedParameters": {
                    "algorithm": "riskgnn-plus",
                    "epochs": requested.get("epochs", 2),
                    "dataset": {"target_count": count},
                },
            }
        if action == "models/predict" and self.prediction is not None:
            return {"items": [deepcopy(self.prediction)]}
        if not self.available:
            raise AppError(503, "MODEL_SERVICE_UNAVAILABLE", "offline")
        return {"status": "queued"}


class Storage:
    async def stat(self, _key):
        return SimpleNamespace(size=123)


def test_business_outbox_idempotency_ownership_and_publication():
    url = os.getenv("RISK_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set RISK_TEST_DATABASE_URL for the PostgreSQL business contract")

    async def exercise():
        schema = "test_business_" + uuid4().hex
        admin = create_async_engine(url)
        async with admin.begin() as connection:
            await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        engine = create_async_engine(url, connect_args={"server_settings": {"search_path": schema}})
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        remote = Remote()
        try:
            async with engine.begin() as connection:
                for model in (
                    User, Dataset, Run, ModelVersion, Dispatch, EnterprisePrediction,
                    EnterpriseImport, EnterpriseRecord,
                ):
                    await connection.run_sync(model.__table__.create)
            async with sessions() as session:
                owner, other, dataset_id = [str(uuid4()) for _ in range(3)]
                session.add(
                    User(id=owner, username="owner", password_hash="hash", display_name="Owner")
                )
                await session.commit()
                source = Dataset(
                    id=dataset_id,
                    owner_id=owner,
                    name="test",
                    filename="source.zip",
                    object_key="input",
                    content_type="application/zip",
                    size=123,
                )
                session.add(source)
                await session.commit()
                service = ModelingService(
                    ModelingRepository(session), ModelingStorage(Storage()), remote
                )
                await service.complete_upload(owner, dataset_id, "request")
                await service.complete_upload(owner, dataset_id, "request-again")
                assert len(list(await session.scalars(select(Dispatch)))) == 1
                with pytest.raises(AppError) as error:
                    await service.get_dataset(other, dataset_id)
                assert error.value.status == 404
                await session.rollback()
                source = await session.get(Dataset, dataset_id)
                source.execution = {
                    "status": "completed",
                    "result": {"supportedRunnerIds": ["riskgnn"]},
                }
                await session.commit()
                key = str(uuid4())
                run = await service.create_run(
                    owner, dataset_id, "experiment", key, {"epochs": 2}, "gateway-id"
                )
                again = await service.create_run(
                    owner, dataset_id, "experiment", key, {"epochs": 2}, "other-id"
                )
                assert again.id == run.id
                assert run.configuration["runnerId"] == "riskgnn"
                dispatch = await session.get(Dispatch, run.id)
                assert dispatch.payload["payload"]["runnerId"] == "riskgnn"
                snapshot = {k: v for k, v in run.configuration.items() if k != "runnerId"}
                assert dispatch.payload["payload"]["configuration"] == snapshot
                assert snapshot["resolvedParameters"]["dataset"]["target_count"] == 4000
                with pytest.raises(AppError) as invalid:
                    await service.create_run(
                        owner,
                        dataset_id,
                        "bad config",
                        str(uuid4()),
                        {"dataset": {"target_count": 0}},
                        "invalid",
                    )
                assert invalid.value.status == 422
                with pytest.raises(AppError) as parameters_conflict:
                    await service.create_run(
                        owner,
                        dataset_id,
                        "experiment",
                        key,
                        {"epochs": 2, "dataset": {"target_count": 60}},
                        "conflict",
                    )
                assert parameters_conflict.value.status == 409
                with pytest.raises(AppError) as conflict:
                    await service.create_run(
                        owner,
                        dataset_id,
                        "experiment",
                        key,
                        {"epochs": 2},
                        "conflict",
                        runner_id="riskgnn-node-only",
                    )
                assert conflict.value.code == "MODELING_STATE_INVALID"
                source.execution = {"status": "completed", "result": {"supportedRunnerIds": []}}
                await session.commit()
                with pytest.raises(AppError) as incompatible:
                    await service.create_run(
                        owner, dataset_id, "bundle", str(uuid4()), {"epochs": 2}, "incompatible"
                    )
                assert incompatible.value.code == "MODELING_MODEL_INCOMPATIBLE"
                assert incompatible.value.status == 422
                assert len(list(await session.scalars(select(Run)))) == 1
                with pytest.raises(AppError):
                    await service.create_run(
                        owner, dataset_id, "different", key, {"epochs": 2}, "conflict"
                    )
                assert len(list(await session.scalars(select(Dispatch)))) == 2
                # Atomic transaction: no partial run or outbox row survives a failed commit.
                await session.rollback()
                bad_id = str(uuid4())
                session.add(
                    Run(
                        id=bad_id,
                        owner_id="missing",
                        dataset_id=dataset_id,
                        name="bad",
                        request_key=str(uuid4()),
                        configuration={"epochs": 2},
                    )
                )
                service.enqueue(bad_id, "train", {}, "bad")
                with pytest.raises(IntegrityError):
                    await session.commit()
                await session.rollback()
                assert await session.get(Dispatch, bad_id) is None
                run = await session.scalar(select(Run).where(Run.request_key == key))
                run.execution = {
                    "status": "completed",
                    "result": {"sha256": "digest", "report": {"independentReload": True}},
                }
                await session.commit()
                first = await service.publish(owner, run.id, "version")
                second = await service.publish(owner, run.id, "new name")
                assert first.id == second.id and second.name == "version"
                with pytest.raises(AppError):
                    await service.repository.version(other, first.id)
                # Same request and rerun keep their frozen values after defaults change.
                source = await session.get(Dataset, dataset_id)
                source.execution = {
                    "status": "completed",
                    "result": {"supportedRunnerIds": ["riskgnn"]},
                }
                await session.commit()
                remote.target_count = 60
                config_calls = sum(call[0] == "models/configuration" for call in remote.calls)
                repeated = await service.create_run(
                    owner, dataset_id, "experiment", key, {"epochs": 2}, "repeat"
                )
                assert (
                    repeated.configuration["resolvedParameters"]["dataset"]["target_count"] == 4000
                )
                rerun = await service.rerun(owner, run.id, str(uuid4()), "rerun")
                assert rerun.retry_of == run.id
                assert rerun.configuration["resolvedParameters"] == snapshot["resolvedParameters"]
                assert rerun.configuration["requestedParameters"] == snapshot["resolvedParameters"]
                assert (
                    sum(call[0] == "models/configuration" for call in remote.calls) == config_calls
                )
            async with sessions() as session:
                service = ModelingService(
                    ModelingRepository(session), ModelingStorage(Storage()), remote
                )
                recommended = ["riskgnn-plus", "gcn", "rgcn"]
                manual = ["riskgnn-plus", "gcn", "hgt"]
                comparison = Run(
                    id=str(uuid4()), owner_id=owner, dataset_id=dataset_id, name="comparison",
                    request_key=str(uuid4()), configuration={},
                    execution={
                        "status": "completed",
                        "result": {
                            "sha256": "comparison-digest", "format": "riskgnn-comparison-v1",
                            "profile": {"algorithm": "Majority vote"},
                            "report": {
                                "independentReload": True, "recommended": recommended,
                                "votingOptions": [
                                    {"members": recommended, "test": {"f1": 0.7}},
                                    {"members": manual, "test": {"f1": 0.6}},
                                ],
                            },
                        },
                    },
                )
                comparison_id = comparison.id
                session.add(comparison)
                await session.commit()
                with pytest.raises(AppError) as invalid:
                    await service.publish(owner, comparison_id, "vote", voters=["gcn"] * 3)
                assert invalid.value.status == 422
                await session.rollback()
                vote = await service.publish(owner, comparison_id, "vote", voters=manual[::-1])
                assert vote.artifact["voters"] == manual
                assert vote.artifact["report"]["metrics"] == {"f1": 0.6}
                replay = await service.publish(owner, comparison_id, "vote", voters=manual)
                assert replay.id == vote.id
                with pytest.raises(AppError) as changed:
                    await service.publish(owner, comparison_id, "vote", voters=recommended)
                assert changed.value.status == 409

                company_id = "test-company"
                previous_result = {
                    "companyId": company_id, "probability": 2 / 3, "predictedLabel": 1,
                    "scoreKind": "vote_share",
                }
                session.add(EnterprisePrediction(
                    model_id=vote.id, company_id=company_id, dataset_id=dataset_id,
                    result=previous_result,
                ))
                await session.commit()
                remote.prediction = {
                    **previous_result,
                    "voting": {
                        "positiveVotes": 2, "requiredVotes": 2,
                        "members": [
                            {"algorithm": name, "score": 0.7 if i < 2 else 0.2,
                             "threshold": 0.5, "vote": int(i < 2)}
                            for i, name in enumerate(manual)
                        ],
                    },
                }
                result = await service.predict(owner, vote.id, [company_id], "vote-request")
                assert remote.calls[-1][1]["voters"] == manual
                saved = await session.get(EnterprisePrediction, (vote.id, company_id))
                assert saved.result == result["items"][0] == remote.prediction
                voting_explanation = {
                    "method": "voting-training-median-intervention-v1",
                    "referenceCount": 10, "sourceSha256": "d" * 64, "features": [],
                }
                remote.prediction = {**remote.prediction, "votingExplanation": voting_explanation}
                await service.predict(
                    owner, vote.id, [company_id], "vote-explanation", explain=True,
                )
                assert remote.calls[-1][1]["explain"] is True
                remote.prediction = {
                    key: val for key, val in remote.prediction.items() if key != "votingExplanation"
                }
                await service.predict(owner, vote.id, [company_id], "vote-replay")
                await session.refresh(saved)
                assert saved.result["votingExplanation"] == voting_explanation
                session.add(EnterpriseImport(
                    dataset_id=dataset_id, sha256="d" * 64, manifest={}, counts={},
                ))
                await session.flush()
                session.add(EnterpriseRecord(
                    dataset_id=dataset_id, sequence=1, kind="company", node_id=company_id,
                    snapshot="test", data={"name": "Sample"}, members=[],
                ))
                await session.commit()
                reports = ReportRepository(session)
                vote_id = vote.id
                report = await reports.graph(owner, dataset_id, vote_id, company_id)
                assert not session.in_transaction()
                assert report.company == "Sample" and report.score == 2 / 3
                assert len(report.tables[0].rows) == 3
                with pytest.raises(AppError) as denied:
                    await reports.graph(other, dataset_id, vote_id, company_id)
                assert denied.value.status == 404
                with pytest.raises(AppError) as missing:
                    await reports.graph(owner, dataset_id, vote_id, "another-company")
                assert missing.value.code == "REPORT_SOURCE_NOT_FOUND"

            assert await deliver_one(sessions, remote)
            async with sessions.begin() as session:
                pending = list(await session.scalars(select(Dispatch)))
                assert not any(row.delivered for row in pending)
                await session.execute(update(Dispatch).values(available_at=datetime.now(UTC)))
            remote.available = True
            assert await deliver_one(sessions, remote)
            assert await deliver_one(sessions, remote)
            assert await deliver_one(sessions, remote)
            assert not await deliver_one(sessions, remote)
            assert any(call[2] == "gateway-id" for call in remote.calls)
            # Retired generations remain stored, but cannot be listed or accessed.
            async with sessions() as session:
                repository = ModelingRepository(session)
                for model in (Dataset, Run, ModelVersion):
                    stored = list(await session.scalars(select(model)))
                    assert stored
                    await session.execute(update(model).values(protocol_generation=1))
                    await session.commit()
                    assert await repository.page(model, owner, 1, 10) == ([], 0)
                    with pytest.raises(AppError) as retired:
                        await repository.owned(model, owner, stored[0].id)
                    assert retired.value.status == 404
                    assert len(list(await session.scalars(select(model)))) == len(stored)

        finally:
            await engine.dispose()
            async with admin.begin() as connection:
                await connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
            await admin.dispose()

    asyncio.run(exercise())
