import asyncio
from decimal import Decimal
from io import BytesIO
from unittest.mock import AsyncMock, Mock
from xml.etree import ElementTree
from zipfile import ZipFile

from risk_api.errors import AppError
from risk_api.modules.assistant.tools.credit_indicators import credit_indicator_tools, field_mapping
from risk_api.modules.credit_indicators.calculation import calculate
from risk_api.modules.modeling.service import ModelingStorage
from risk_api.modules.modeling.workbench_model import EnterpriseRecord

DATASET_ID = "4f8fe332-b027-42de-a74f-0e937f6489b0"


def test_indicators_preserve_missing_and_calculate_working_capital():
    custom = {
        "annual_sales": 3600, "cost_of_sales": 1800,
        "average_inventory": 100, "average_receivables": 200, "average_payables": 25,
        "average_prepayments": 0, "average_advances_received": 0,
        "sales_margin": "10%", "expected_revenue_growth": 0,
        "own_funds": 35, "existing_working_capital_loans": 0, "other_committed_finance": 0,
        "covered_neighbors": 0, "adverse_neighbors": 0,
    }
    data = {"attributes": {
        "assets": 200, "current_assets": 100, "current_liabilities": 40,
        "noncurrent_liabilities": 20, **custom,
    }}
    result = calculate(data, field_mapping({name: f"attributes.{name}" for name in custom}))
    assert result["debt_to_assets"].value == Decimal("0.3")
    assert result["current_ratio"].value == Decimal("2.5")
    assert result["net_turnover_days"].value == Decimal(35)
    assert result["working_capital_need"].value == Decimal(315)
    assert result["funding_gap"].value == Decimal(280)
    assert result["neighbor_adverse_rate"].value is None
    assert result["cash_ratio"].reasons == ("cash",)


def test_credit_tools_export_limited_owner_data_as_real_xlsx(monkeypatch):
    async def run():
        record = EnterpriseRecord(
            node_id="0001", snapshot="train", data={
                "name": "=1+1",
                "attributes": {"current_assets": 100, "current_liabilities": 50},
                "sourceRecord": {"file": "train.jsonl", "line": 1},
            },
        )
        session = AsyncMock()
        session.scalars.return_value = [record]
        context = AsyncMock()
        context.__aenter__.return_value = session
        sessions = Mock(return_value=context)
        source = AsyncMock()
        monkeypatch.setattr(
            "risk_api.modules.assistant.tools.credit_indicators.DecisionRepository",
            lambda _: Mock(source=source),
        )
        storage = AsyncMock()
        storage.presign_get.return_value.url = "http://localhost/download.xlsx"
        tools = {
            tool.tool_name: tool
            for tool in credit_indicator_tools(sessions, "owner-a", ModelingStorage(storage))
        }
        inspection = await tools["inspect_credit_indicator_fields"](dataset_id=DATASET_ID)
        assert inspection["content"][0]["json"]["fields"]["attributes.current_assets"] == 1
        export = tools["export_credit_indicators"]
        result = await export(dataset_id=DATASET_ID)
        source.assert_awaited_with("owner-a", DATASET_ID)
        assert result["status"] == "success"
        payload = result["content"][0]["json"]
        assert payload["indicatorsCalculated"]["current_ratio"] == 1
        assert payload["indicatorsCalculated"]["debt_to_assets"] == 0
        key, content = storage.upload_bytes.await_args.args
        assert key.startswith("credit-indicators/owner-a/")
        assert payload["downloadUrl"] == "http://localhost/download.xlsx"
        with ZipFile(BytesIO(content)) as archive:
            ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
            summary = ElementTree.fromstring(archive.read("xl/worksheets/sheet1.xml"))
            assert summary.find(".//s:f", ns) is None
            assert summary.find(".//s:c[@r='J2']/s:v", ns).text == "2"
            strings = archive.read("xl/sharedStrings.xml").decode()
            assert "=1+1" in strings and "0001" in strings and "train.jsonl" in strings

        storage.reset_mock()
        source.side_effect = AppError(404, "MODELING_RESOURCE_NOT_FOUND", "Resource not found")
        denied = await export(dataset_id=DATASET_ID)
        assert denied["status"] == "error"
        storage.upload_bytes.assert_not_called()

    asyncio.run(run())
