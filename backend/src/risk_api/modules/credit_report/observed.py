import json

from risk_api.modules.credit_indicators.calculation import (
    INDICATORS,
    calculate,
    source_value,
)
from risk_api.modules.credit_report.report import display_indicator
from risk_api.modules.decision.model import FinancialPrediction
from risk_api.modules.modeling.workbench_model import EnterpriseRecord


def observed_report(
    dataset_name: str,
    record: EnterpriseRecord,
    mapping: dict[str, str],
    graph: dict | None,
    prediction: FinancialPrediction | None,
) -> dict:
    data = record.data
    company_id = source_value(data, "properties.company_id") or record.node_id or ""
    measurements = calculate(data, mapping)
    metrics, details = [], []
    for indicator in INDICATORS:
        measured = measurements[indicator.key]
        displayed = display_indicator(measured.value, indicator.unit)
        if measured.value is not None:
            metrics.append([indicator.label, displayed, "F1"])
        else:
            displayed += " · " + "、".join(measured.reasons)
        details.append([indicator.label, indicator.formula, indicator.unit, displayed])

    edges, events, evidence = [], [], [
        ["F1", f"{dataset_name} · {record.node_id} · "
               + json.dumps(data.get("sourceRecord") or {}, ensure_ascii=False)],
    ]
    if graph:
        nodes = {node["id"]: node for node in graph["nodes"]}
        for edge in graph["edges"]:
            source, target = nodes[edge["source"]], nodes[edge["target"]]
            ref = edge["id"]
            when = edge["data"].get("time") or "日期未提供"
            evidence.append([ref, json.dumps(
                edge["data"].get("sourceRecord") or {}, ensure_ascii=False,
            )])
            if edge["kind"] == "event":
                events.append([ref, target["label"], edge["label"], when, "数据集事件关系"])
            else:
                edges.append([ref, source["label"], edge["label"], target["label"], when])
    graph_status = (
        f"显示 {len(edges)} 条关系和 {len(events)} 条事件关系。"
        if edges or events else "本次观测的图谱没有返回关系或事件证据，事件覆盖待核实。"
    )
    if graph and graph.get("truncated"):
        graph_status += "图查询结果已截断。"

    risk = "同一观测尚无已保存的财务风险预测。"
    if prediction is not None:
        result = prediction.result
        score = result["rawProbabilities"]["event"] * 100
        risk = (f"原始事件参考分为 {score:.2f}/100。目标 {result['target']}。"
                f"模型版本 {result['modelVersion']}。"
                "该分数用于模型预测目标的风险参考。")
        evidence.append(["M1", f"已保存预测 {prediction.id} · {prediction.created_at.isoformat()}"])

    return {
        "dataType": "工作台数据",
        "notice": "报告按所选观测编制。关系与事件来自同一数据集快照。",
        "asOf": str(source_value(data, mapping["observation_date"]) or "观测日期未提供"),
        "company": {"id": str(company_id), "name": str(data.get("name") or company_id),
                    "sector": str(data.get("sector") or "行业未提供")},
        "creditLimit": None,
        "decisionStatus": "资料不足，尚未完成授信额度评估",
        "caps": [],
        "metrics": metrics,
        "indicatorDetails": details,
        "graph": edges,
        "events": events,
        "evidence": evidence,
        "sections": [
            {"topic": "财务与经营", "analysis": (
                f"已计算 {len(metrics)} 项指标。其余项目的缺失原因在计算口径表中。"
            ), "sources": "F1"},
            {"topic": "信用与关系证据", "analysis": graph_status, "sources": dataset_name},
            {"topic": "风险预测", "analysis": risk, "sources": "M1" if prediction else "F1"},
            {"topic": "授信评估", "analysis": (
                "本报告记录已取得的指标和风险证据。"
                "建议额度需取得并验证资金需求、逐期偿债能力和贷款方政策上限。"
            ), "sources": "F1"},
        ],
    }
