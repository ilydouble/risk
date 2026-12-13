import asyncio
from unittest.mock import AsyncMock

from risk_api.modules.assistant.tools.workbench_credit_report import credit_report_tools
from risk_api.modules.credit_report.decision import suggest_credit_limit
from risk_api.modules.credit_report.demo import BORROWER
from risk_api.modules.credit_report.observed import observed_report
from risk_api.modules.credit_report.report import analyze_demo, build_html, ownership_paths
from risk_api.modules.modeling.service import ModelingStorage
from risk_api.modules.modeling.workbench_model import EnterpriseRecord


def test_demo_credit_indicators_and_graph_paths():
    report = analyze_demo()
    assert report["creditLimit"] == {
        "amount": "900000", "currency": "CNY", "constraint": "贷款方政策上限",
    }
    assert [cap[1] for cap in report["caps"]] == [
        "¥1,800,000.00", "¥1,066,666.67", "¥900,000.00",
    ]
    metrics = {name: value for name, value, _ in report["metrics"]}
    assert metrics["关联不良率"] == "100.0%"
    assert metrics["关联事件资料覆盖率"] == "50.0%"
    assert metrics["最大客户应收占比"] == "62.5%"
    assert ownership_paths(BORROWER, "2023-01-01") == {BORROWER: ()}
    assert report["events"][1][-1] == "E1 → E2"


def test_report_tool_uploads_printable_report_under_current_owner():
    async def run():
        storage = AsyncMock()
        storage.presign_get.return_value.url = "http://localhost/report.html"
        tools = {tool.tool_name: tool
                 for tool in credit_report_tools("owner-a", ModelingStorage(storage))}
        requirements = await tools["credit_report_requirements"]()
        assert requirements["content"][0]["json"]["indicators"][0]["formula"]
        result = await tools["generate_demo_credit_report"]()
        assert result["status"] == "success"
        assert result["content"][0]["json"]["downloadUrl"] == "http://localhost/report.html"
        key, content = storage.upload_bytes.await_args.args
        assert key.startswith("credit-reports/owner-a/")
        report = content.decode()
        assert "模拟数据" in report and "900,000.00 CNY" in report and "E1 → E2" in report
        assert "Content-Security-Policy" in report

    asyncio.run(run())


def test_report_renderer_uses_supplied_evidence_and_no_amount_on_missing_inputs():
    report = analyze_demo()
    report.update({
        "dataType": "测试资料", "notice": "现金流未提供。",
        "company": {"name": "来源企业 <甲>", "id": "T-01", "sector": "制造业"},
        "creditLimit": None, "decisionStatus": "资料不足", "caps": [], "graph": [],
        "events": [], "sections": [], "evidence": [["Q1", "来源记录 73"]], "appendices": [],
    })
    html = build_html(report).decode()
    assert "来源企业 &lt;甲&gt;" in html and "资料不足" in html and "来源记录 73" in html
    assert "示例企业" not in html and "900,000" not in html


def test_credit_limit_handles_missing_and_tied_caps():
    missing = suggest_credit_limit(100, None, 70, "CNY")
    assert missing == {"status": "资料不足", "creditLimit": None, "missing": ["偿债能力上限"]}
    tied = suggest_credit_limit(100, 70, 70, "CNY")
    assert tied["creditLimit"]["constraint"] == "偿债能力上限、贷款方政策上限"


def test_observed_report_uses_workbench_identity_and_suppresses_unavailable_credit():
    from risk_api.modules.credit_indicators.calculation import DEFAULT_FIELDS

    record = EnterpriseRecord(
        node_id="sample-1", snapshot="import", data={
            "name": "企业甲", "properties": {"company_id": "0001"},
            "attributes": {"current_assets": 90, "current_liabilities": 100},
        },
    )
    report = observed_report("导入财务", record, DEFAULT_FIELDS, None, None)
    assert report["company"]["id"] == "0001"
    assert ["流动比率", "0.90", "F1"] in report["metrics"]
    assert report["creditLimit"] is None
    assert "资料不足" in build_html(report).decode()
