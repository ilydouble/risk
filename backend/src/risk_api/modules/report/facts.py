"""Printable facts from one saved prediction. Only curated signals go to the writer."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from math import isfinite

from risk_api.modules.decision.contracts import FinancialScore, FinancialSource
from risk_api.modules.decision.model import FinancialPrediction
from risk_api.modules.modeling.workbench_model import EnterprisePrediction, ModelVersion


@dataclass
class Table:
    title: str
    columns: tuple[str, ...]
    rows: Sequence[tuple[str, ...]]
    note: str = ""


@dataclass
class Report:
    company: str
    identity: str
    kind: str
    score_title: str
    score: float
    conclusion: str
    context: list[tuple[str, str]]
    trace: list[tuple[str, str]]
    warnings: list[str]
    signals: list[str]
    review: str
    tables: list[Table] = field(default_factory=list)
    comparisons: list[tuple[str, float, float]] = field(default_factory=list)


def label(value: object, limit: int = 120) -> str:
    text = " ".join(str(value or "").split())
    return (text[:limit] + "…" if len(text) > limit else text) or "未提供"


def timestamp(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


def number(value: object) -> str:
    if isinstance(value, bool) or not isinstance(value, int | float) or not isfinite(value):
        return "—"
    if abs(value) >= 1e16 or 0 < abs(value) < 0.0001:
        return f"{value:.5g}"
    return f"{value:,.4f}".rstrip("0").rstrip(".")


FINANCIAL_FIELDS = {
    "assets": "资产总额",
    "fixed_assets": "固定资产",
    "current_assets": "流动资产",
    "cash": "现金",
    "debtors": "应收款项",
    "stocks": "存货",
    "current_liabilities": "流动负债",
    "noncurrent_liabilities": "非流动负债",
    "net_current_assets": "净流动资产",
    "net_assets": "净资产",
    "equity": "权益",
    "revenue": "营业收入",
    "operating_profit_loss": "营业损益",
    "profit_before_tax": "税前利润",
    "profit_loss": "本期损益",
    "current_ratio": "流动比率",
    "cash_ratio": "现金比率",
    "average_employees": "平均员工人数",
}


def financial_report(row: FinancialPrediction) -> Report:
    source = FinancialSource.model_validate(row.source)
    result = FinancialScore.model_validate(row.result)
    features = row.input_snapshot["features"]
    raw = result.rawProbabilities.event
    calibrated = result.calibratedProbabilities
    report = Report(
        company=label(source.companyName or source.companyId),
        identity=label(source.companyId, 512),
        kind="企业财务风险",
        score_title="破产风险参考分",
        score=raw,
        conclusion="预测目标为观测期后 12 个月内首次观察到正式破产程序。"
        "参考分取原始事件候选分乘以 100，分值越高，模型越倾向于事件发生。",
        context=[
            ("观测月份", label(source.observationMonth)),
            ("注册国家或地区", label(features.get("historical_country_of_incorporation"))),
            ("法律形式", label(features.get("historical_legal_form"))),
            ("原始事件候选分", f"{raw:.6f}"),
            ("校准事件候选分", f"{calibrated.event:.6f}" if calibrated else "未提供"),
        ],
        trace=[
            ("预测记录", row.id),
            ("预测时间", timestamp(row.created_at)),
            ("模型版本", result.modelVersion),
            ("模型清单 SHA-256", result.manifestSha256),
            ("数据集", label(source.datasetId)),
            ("观测记录", label(source.recordId, 512)),
            ("输入 SHA-256", result.stateSha256),
        ],
        warnings=[
            "分数仅适用于匹配研究样本，不能解释为实际破产概率或总体违约概率。",
            *result.limitations,
        ],
        signals=[
            "财务模型更倾向于发生正式破产事件"
            if raw > 0.5
            else "财务模型更倾向于未发生正式破产事件"
            if raw < 0.5
            else "两项候选分相同"
        ],
        review="请核实财务报表的期间、币种和完整性，并结合近期现金流与到期债务复核。",
    )
    currency = label(features.get("financial_currency"), 24)
    previous = label(features.get("financial_previous_currency"), 24)
    rows = []
    if features.get("profit_loss") is not None and number(features["profit_loss"]) != "—":
        if features["profit_loss"] < 0:
            report.signals.append("本期损益为负")
        elif features["profit_loss"] > 0:
            report.signals.append("本期损益为正")
    for key, name in FINANCIAL_FIELDS.items():
        current, prior = features.get(key), features.get(key + "_previous")
        if current is None and prior is None:
            continue
        unit = features.get(key + "_previous_unit")
        rows.append((name, number(current), number(prior), label(unit, 24) if unit else "—"))
        if (
            key in ("current_ratio", "cash_ratio")
            and number(prior) != "—"
            and number(current) != "—"
        ):
            direction = "上升" if current > prior else "下降" if current < prior else "持平"
            report.signals.append(f"{name}较上期{direction}")
            if min(current, prior) >= 0 and max(current, prior) > 0:
                report.comparisons.append((name, current, prior))
    if rows and not features.get("financial_missing"):
        report.tables.append(
            Table(
                "财务摘要",
                ("项目", f"本期 · {currency}", f"上期 · {previous}", "上期单位"),
                rows,
                "金额沿用原始币种与单位，未折算。比率及人数不适用币种。横线表示未提供。",
            )
        )
    else:
        report.comparisons.clear()
        report.signals = ["缺少可展示的财务观测，不足以判断企业偿债能力"]
        report.warnings.insert(0, "本次没有可列示的财务指标，参考分不得单独用于判断。")
    return report


FEATURE_NAMES = {
    "age_months": "企业年龄（月）",
    "n_charges": "抵押登记数量",
    "n_charges_outstanding": "未解除抵押数量",
    "addr_company_count": "同地址企业数",
    "n_net_dir": "董事网络数量",
    "max_span": "最大跨度",
    "sum_span": "累计跨度",
}


def graph_report(
    row: EnterprisePrediction,
    model: ModelVersion,
    name: str | None,
    relations: Sequence[tuple[str, ...]],
) -> Report:
    result = row.result
    vote = result.get("scoreKind") == "vote_share"
    details = result.get("voting")
    explanation = result.get("votingExplanation" if vote else "explanation") or {}
    profile = model.artifact.get("profile", {})
    metrics = model.artifact.get("report", {}).get("metrics", {})
    outcome = f"预测类别为 {result['predictedLabel']}"
    if vote:
        outcome = "判为高风险" if result["predictedLabel"] == 1 else "未达到高风险投票门槛"
    conclusion = outcome + "。"
    if vote and details:
        conclusion += (
            f"共 {len(details['members'])} 个成员模型，其中 "
            f"{details['positiveVotes']} 个投高风险票，判定门槛为 "
            f"{details['requiredVotes']} 票。"
        )
    warnings = ["参考分为高风险票数占比乘以 100。" if vote else "参考分为状态分类分数乘以 100。"]
    warnings.extend(explanation.get("warnings") or ["分数未经校准，不代表未来违约概率。"])
    if metrics.get("rocAuc") is not None and metrics["rocAuc"] <= 0.5:
        warnings.append("测试 ROC-AUC 未超过 0.5，模型区分能力不足。")
    matrix = metrics.get("confusionMatrix")
    if matrix and len(matrix) == 2 and matrix[0][0] + matrix[1][0] == 0:
        warnings.append("测试样本全部判为正例，结果不宜用于业务判断。")
    report = Report(
        company=label(name or row.company_id),
        identity=row.company_id,
        kind="企业状态预测",
        score_title="高风险投票参考分" if vote else "状态分类参考分",
        score=result["probability"],
        conclusion=conclusion,
        context=[
            ("模型名称", label(model.name)),
            ("预测目标", label(profile.get("target"), 260)),
            ("测试 ROC-AUC", number(metrics.get("rocAuc"))),
            ("证据不确定性", number(result.get("uncertainty"))),
            ("分支冲突度", number(result.get("conflict"))),
        ],
        trace=[
            ("数据集", row.dataset_id),
            ("模型版本", model.id),
            ("模型 SHA-256", label(model.artifact.get("sha256"))),
            ("数据 SHA-256", label(explanation.get("sourceSha256") or profile.get("sourceSha256"))),
            ("首次保存", timestamp(row.created_at)),
        ],
        warnings=warnings,
        signals=[outcome] if vote else ["仅提供企业状态分类，需核实标签定义"],
        review="请核实预测标签的业务含义、测试样本代表性及原始记录，再结合其他资料复核。",
    )
    if len(warnings) > 2:
        report.signals.append("需特别关注模型测试质量警告，谨慎解读结果")
    if details:
        report.comparisons = [
            (label(m["algorithm"], 30), m["score"], m["threshold"]) for m in details["members"]
        ]
        report.tables.append(
            Table(
                "成员模型投票",
                ("成员模型", "分数", "阈值", "高风险票"),
                [
                    (
                        label(m["algorithm"]),
                        number(m["score"]),
                        number(m["threshold"]),
                        "是" if m["vote"] else "否",
                    )
                    for m in details["members"]
                ],
            )
        )
    features = explanation.get("features", [])
    report.warnings.extend(explanation.get("limitations", []))
    if features:
        rows = []
        if not vote:
            features = sorted(features, key=lambda x: abs(x["delta"]), reverse=True)
        for item in features[:20]:
            key = item["feature"]
            change = (
                f"{item['positiveVotesAtReference']} 票 / 类别 {item['predictedLabelAtReference']}"
                if vote
                else f"{item['delta'] * 100:+.3f} 个百分点"
            )
            rows.append(
                (
                    FEATURE_NAMES.get(key, label(key, 60)),
                    number(item["value"]),
                    number(item["referenceValue"]),
                    change,
                )
            )
        report.tables.append(
            Table(
                "特征敏感性",
                ("特征", "原值", "参考值", "替换后结果" if vote else "原分减替换后"),
                rows,
                f"逐项替换为 {explanation['referenceCount']} 家训练企业的中位数，"
                f"固定其他输入及关系图。列示 {len(rows)} / {len(features)} 项。"
                "敏感性不等于 SHAP 或因果贡献，各项不可相加。",
            )
        )
        if vote:
            changed = any(
                x["predictedLabelAtReference"] != result["predictedLabel"] for x in features
            )
            report.signals.append("存在替换后改判的特征" if changed else "单项替换均未改变类别")
        else:
            for item in features[:3]:
                if item["feature"] in FEATURE_NAMES and item["delta"]:
                    direction = "升高" if item["delta"] < 0 else "降低"
                    report.signals.append(
                        f"{FEATURE_NAMES[item['feature']]}替换为中位数后分数{direction}"
                    )
    else:
        report.warnings.append("该预测尚未保存特征敏感性结果。")
    if relations:
        report.tables.append(
            Table(
                "企业关联记录",
                ("记录类型", "来源或成员数", "目标或类别"),
                relations,
                "按导入顺序摘录同一快照的前 8 条记录。存在关联不表明该关系对风险有贡献。",
            )
        )
    return report
