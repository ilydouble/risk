import asyncio
import json
from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from risk_api.app import create_app
from risk_api.modules.chat.service import ChatService
from risk_api.modules.modeling.workbench_model import EnterprisePrediction, ModelVersion
from risk_api.modules.report import service
from risk_api.modules.report.facts import graph_report
from risk_api.shared.config import LlmConnectionType, Settings


def prediction():
    row = EnterprisePrediction(
        model_id="model",
        company_id="internal-id",
        dataset_id="dataset",
        created_at=datetime.now(UTC),
        result={
            "probability": 0.35,
            "predictedLabel": 0,
            "explanation": {
                "referenceCount": 200,
                "features": [
                    {
                        "feature": "age_months",
                        "value": 32,
                        "referenceValue": 80,
                        "delta": 0.13,
                    }
                ],
            },
        },
    )
    model = ModelVersion(id="model", name="Private model", artifact={})
    return graph_report(row, model, '<img src="https://example.org/image">', [])


def test_report_contract_rejects_inline_results_and_requires_session():
    with TestClient(create_app(), headers={"Origin": "http://localhost:18080"}) as client:
        source = {"kind": "financial", "predictionId": str(uuid4())}
        endpoint = "/api/v1/report/credit"
        assert client.post(endpoint, json={"source": source}).status_code == 401
        saved = {"kind": "saved", "reportId": str(uuid4())}
        assert client.post(endpoint, json={"source": saved}).status_code == 401
        for invalid in [
            source | {"score": 0.8},
            source | {"kind": "graph"},
            saved | {"owner": "another"},
            saved | {"reportId": "invalid"},
        ]:
            assert client.post(endpoint, json={"source": invalid}).status_code == 422


def test_offline_pdf_disallows_remote_endpoints_and_embedded_markup(monkeypatch):
    def unexpected_request(request):
        pytest.fail("Offline fallback must not send a model request")

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(unexpected_request)) as http:
            chat = ChatService(http, "https://example.org/v1/chat/completions", "", "remote")
            report = prediction()
            assert report.tables[0].rows[0][-1] == "+13.000 个百分点"
            name, pdf, used_model = await service.generate(report, chat)
            assert name.endswith(".pdf") and not used_model
            assert pdf.startswith(b"%PDF-")

    monkeypatch.setattr(
        service,
        "settings",
        Settings(
            llm_connection_type=LlmConnectionType.QWEN_SELF_HOSTED,
        ),
    )
    asyncio.run(exercise())


def test_private_writer_receives_only_signals_and_falls_back_on_invalid_reply(monkeypatch):
    monkeypatch.setattr(
        service,
        "settings",
        Settings(
            llm_connection_type=LlmConnectionType.QWEN_SELF_HOSTED,
        ),
    )
    valid = {"summary": "企业年龄替换后分数降低。", "review": "请核实原始登记信息。"}

    async def exercise():
        async def respond(request):
            body = json.loads(request.content)
            assert "企业年龄" in body["messages"][-1]["content"]
            assert all(key not in str(body) for key in ["internal-id", "Private model", "img"])
            assert not body["chat_template_kwargs"]["enable_thinking"]
            return httpx.Response(200, json={"choices": [{"message": {"content": response}}]})

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            chat = ChatService(http, "http://172.16.4.3:8080/v1/chat/completions", "", "qwen")
            response = json.dumps(valid)
            result = await service.commentary(prediction(), chat)
            assert result and result.summary == valid["summary"]
            for invalid in ["invalid", json.dumps(valid | {"review": "建议授信五十万元。"})]:
                response = invalid
                assert await service.commentary(prediction(), chat) is None
            monkeypatch.setattr(service, "WRITER_TIMEOUT", 0.001)

            async def stalled(request):
                await asyncio.sleep(0.2)
                pytest.fail("Writer was not cancelled")

            async with httpx.AsyncClient(transport=httpx.MockTransport(stalled)) as slow:
                chat = ChatService(slow, chat.url, "", "qwen")
                assert await service.commentary(prediction(), chat) is None

    asyncio.run(exercise())
