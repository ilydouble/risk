from collections import deque
from collections.abc import Iterable
from decimal import Decimal
from html import escape

from risk_api.modules.credit_indicators.calculation import INDICATORS, calculate
from risk_api.modules.credit_report import demo
from risk_api.modules.credit_report.decision import suggest_credit_limit


def ownership_paths(root: str, as_of: str) -> dict[str, tuple[str, ...]]:
    paths: dict[str, tuple[str, ...]] = {root: ()}
    pending = deque([root])
    while pending:
        current = pending.popleft()
        for ref, source, target, kind, _, valid_from in demo.RELATIONSHIPS:
            if kind != "owns" or valid_from > as_of:
                continue
            peer = target if current == source else source if current == target else None
            if peer is not None and peer not in paths:
                paths[peer] = (*paths[current], ref)
                pending.append(peer)
    return paths


def amount(value: Decimal | int) -> str:
    return f"¥{value:,.2f}"


def display_indicator(value: Decimal | None, unit: str) -> str:
    if value is None:
        return "缺失"
    if unit == "%":
        return f"{value:.2%}"
    if unit == "原币":
        return amount(value)
    return f"{value:.2f}"


def analyze_demo() -> dict:
    borrower = demo.BORROWER
    company = demo.COMPANIES[borrower]
    paths = ownership_paths(borrower, demo.AS_OF)
    peers = paths.keys() - {borrower}
    covered = peers & demo.EVENT_COVERAGE
    events = [
        (ref, entity, kind, date)
        for ref, entity, kind, date in demo.ADVERSE_EVENTS
        if "2025-07-01" <= date <= demo.AS_OF and entity in demo.EVENT_COVERAGE
    ]
    peer_events = {entity for _, entity, _, _ in events if entity in covered}
    fields = {
        **demo.FINANCIAL["F1"], **demo.FINANCIAL["F2"],
        "adverse_neighbors": len(peer_events), "covered_neighbors": len(covered),
        "total_neighbors": len(peers),
    }
    indicators = calculate(fields, {key: key for key in fields})

    def result(key: str) -> Decimal:
        value = indicators[key].value
        if value is None:
            raise ValueError(f"Demo scenario must provide {key}")
        return value

    # This demonstration uses a one-year bullet loan and a single annual cash-flow period.
    loan, policy = demo.LOAN, demo.POLICY
    need = min(Decimal(str(loan["requested"])), result("funding_gap"))
    capacity = max(Decimal(0), (
        Decimal(str(loan["stressed_cash"])) / Decimal(str(policy["coverage"]))
        - Decimal(str(loan["existing_debt_service"]))
    ) / (1 + Decimal(str(loan["annual_rate"]))))
    remaining = max(0, policy["group_limit"] - policy["group_occupied"])
    caps: list[tuple[str, Decimal | int, str]] = [
        ("资金需求上限", need, "F1、L1"),
        ("偿债能力上限", capacity, "L1、P1"),
        ("贷款方政策上限", min(policy["single_remaining"], remaining), "E1、E2、P1"),
    ]
    decision = suggest_credit_limit(need, capacity, caps[2][1], "CNY")
    credit_limit = decision["creditLimit"]
    limit = Decimal(credit_limit["amount"])
    constrained_by = credit_limit["constraint"]
    top_receivable = max(value for _, _, value in demo.RECEIVABLES)
    total_receivable = sum(value for _, _, value in demo.RECEIVABLES)
    graph = [
        [ref, demo.COMPANIES[source]["name"], detail, demo.COMPANIES[target]["name"], valid_from]
        for ref, source, target, _, detail, valid_from in demo.RELATIONSHIPS
        if valid_from <= demo.AS_OF
    ]
    individual = [event for event in events if event[1] == borrower]
    external = demo.EXTERNAL
    sector_rate = external["sector_events"] / external["sector_observations"]
    key_metrics = [
        ("营收同比", f"{result('revenue_growth'):.1%}", "F1"),
        ("营业利润率", f"{result('operating_margin'):.1%}", "F1"),
        ("资产负债率", f"{result('debt_to_assets'):.1%}", "F1"),
        ("流动比率", f"{result('current_ratio'):.2f} 倍", "F1"),
        ("现金比率", f"{result('cash_ratio'):.2f} 倍", "F1"),
        ("历史逾期率", f"{result('arrears_rate'):.1%}", "F2"),
        ("关联不良率", f"{result('neighbor_adverse_rate'):.1%}", "E1、E2、N0、N2"),
        ("关联事件资料覆盖率", f"{result('neighbor_coverage'):.1%}", "E1、E2、N0"),
        ("最大客户应收占比", f"{top_receivable / total_receivable:.1%}", "E3、E4、T1、T2"),
        ("行业历史不良率", f"{sector_rate:.1%}", "X1"),
    ]
    analyses = [
        {"topic": "经营与资金需求", "analysis": (
            f"营收同比增长 {result('revenue_growth'):.1%}，"
            f"营业利润率为 {result('operating_margin'):.1%}。"
            f"营运资金需求为 {amount(result('working_capital_need'))}，"
            f"扣除已有资金后，新增资金缺口为 {amount(result('funding_gap'))}。"
        ), "sources": "F1、L1"},
        {"topic": "财务与偿债能力", "analysis": (
            f"流动比率 {result('current_ratio'):.2f} 倍，现金比率 {result('cash_ratio'):.2f} 倍。"
            f"按一年期、年利率 {Decimal(str(loan['annual_rate'])):.1%}、到期还本付息，"
            f"压力现金流为 {amount(loan['stressed_cash'])}，"
            f"同期已有应还本息为 {amount(loan['existing_debt_service'])}，"
            f"倒推新增本金上限 {amount(capacity)}。"
        ), "sources": "F1、L1、P1"},
        {"topic": "信用记录与关联风险", "analysis": (
            f"借款主体有 {len(individual)} 项已记录的信用事件。"
            f"两跳股权路径覆盖 {len(peers)} 家关联主体，其中 {len(covered)} 家有事件资料，"
            f"该范围内 {len(peer_events)} 家有不良事件。"
            f"最大客户占样本应收账款的 {top_receivable / total_receivable:.1%}。"
        ), "sources": "E1–E4、F2、N0–N2、T1、T2"},
        {"topic": "抵押与担保", "analysis": (
            "当前演示按无增信口径计算。抵押物估值、受偿顺位和担保合同待补充。"
        ), "sources": "P1"},
        {"topic": "行业与外部环境", "analysis": (
            f"{external['sector']}的模拟历史不良率为 {sector_rate:.1%}，"
            f"来自 {external['sector_observations']} 条模拟观测。"
            f"{external['market']}的模拟风险档位为「{external['market_grade']}」。"
        ), "sources": "X1"},
        {"topic": "综合评述", "analysis": (
            f"在该组假设和指定政策下，建议新增额度 {amount(limit)}。"
            f"限制因素为{constrained_by}。集团剩余额度为 {amount(remaining)}。"
            "工作流仍需核实主要客户回款计划、关联企业风险和增信资料。"
        ), "sources": "F1、L1、E1、E2、P1"},
    ]
    return {
        "dataType": "模拟数据", "asOf": demo.AS_OF,
        "notice": "数据与政策均为虚构，用于演示计算和报告流程。",
        "company": {"id": borrower, **company},
        "creditLimit": credit_limit,
        "caps": [[name, amount(value), ref] for name, value, ref in caps],
        "metrics": key_metrics,
        "indicatorDetails": [
            [item.label, item.formula, item.unit,
             display_indicator(indicators[item.key].value, item.unit)]
            for item in INDICATORS
        ],
        "sections": analyses,
        "graph": graph,
        "events": [
            [ref, demo.COMPANIES[entity]["name"], kind, date,
             " → ".join(paths.get(entity, ())) or "主体事件"]
            for ref, entity, kind, date in events
        ],
        "evidence": [
            ["F1、F2", "模拟财务报表与履约统计"],
            ["E1–E4", "模拟股权及客户关系，见企业关系表"],
            ["N0", "事件资料覆盖主体为示例企业 A 和示例企业 C"],
            ["N1、N2", "模拟信用事件，见事件表"],
            ["T1、T2", "模拟客户应收明细"],
            ["L1、P1", "模拟贷款申请、压力情景和贷款方政策"],
            ["X1", "模拟国别档位与行业不良统计"],
        ],
        "appendices": [
            {"title": "客户应收明细", "headers": ("记录", "客户", "应收余额"),
             "rows": [[ref, demo.COMPANIES[entity]["name"], amount(value)]
                      for ref, entity, value in demo.RECEIVABLES]},
            {"title": "贷款条件及政策", "headers": ("字段", "取值"), "rows": [
                ["申请金额", amount(loan["requested"])],
                ["最低偿债覆盖倍数", policy["coverage"]],
                ["单户剩余额度", amount(policy["single_remaining"])],
                ["集团限额", amount(policy["group_limit"])],
                ["集团已占用", amount(policy["group_occupied"])],
            ]},
            {"title": "财务与履约输入", "headers": ("来源", "字段", "取值"),
             "rows": [[ref, name, value] for ref, values in demo.FINANCIAL.items()
                      for name, value in values.items()]},
        ],
    }


STYLE = """
*{box-sizing:border-box} body{max-width:1000px;margin:0 auto;padding:40px 48px;color:#172c3b;
font:15px/1.65 system-ui,sans-serif} h1{font-size:32px;margin:12px 0} h2{margin:30px 0 10px}
.tag{color:#8a410e;background:#fff2d6;padding:4px 10px;font-weight:650}
.lead{color:#526675} .amount{font-size:27px;font-weight:700}
table{border-collapse:collapse;width:100%;margin:12px 0 24px;table-layout:auto}
th,td{border:1px solid #d9e2e9;padding:7px 10px;text-align:left;vertical-align:top}
th{background:#eaf0f4} td:last-child{font-variant-numeric:tabular-nums}
dd{margin:0 0 9px}
@media(max-width:650px){body{padding:20px 12px} th,td{padding:5px}}
@media print{body{max-width:none;padding:0} tr{break-inside:avoid}
h2,h3{break-after:avoid} thead{display:table-header-group} @page{size:A4;margin:16mm}}
"""


def table(headers: Iterable[str], rows: Iterable[Iterable[object]]) -> str:
    head = "".join(f"<th scope='col'>{escape(text)}</th>" for text in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{escape(str(cell))}</td>" for cell in row) + "</tr>"
        for row in rows
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def build_html(report: dict) -> bytes:
    company = report["company"]
    credit = report.get("creditLimit")
    if credit is None:
        decision = f"<p>授信评估状态 {escape(report['decisionStatus'])}</p>"
    else:
        label = "情景建议新增额度" if report["dataType"] == "模拟数据" else "建议新增额度"
        formatted = f"{Decimal(credit['amount']):,.2f} {escape(credit['currency'])}"
        decision = (f"<p>{label} <strong class='amount'>{formatted}</strong>"
                    f" · 限制因素为{escape(credit['constraint'])}</p>")
    sections = "".join(
        f"<h3>{escape(section['topic'])}</h3><p>{escape(section['analysis'])} "
        f"<small>依据 {escape(section['sources'])}</small></p>"
        for section in report["sections"]
    )
    parts = [
        "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width,initial-scale=1'>",
        "<meta http-equiv='Content-Security-Policy' "
        "content=\"default-src 'none'; style-src 'unsafe-inline'\">",
        f"<title>企业信用评估报告</title><style>{STYLE}</style></head><body>",
        f"<span class='tag'>{escape(report['dataType'])}</span><h1>企业信用评估报告</h1>",
        f"<p class='lead'>{escape(company['name'])} · {escape(company['id'])} · "
        f"{escape(report['asOf'])} · {escape(company['sector'])}</p>",
        decision,
        f"<p class='lead'>{escape(report['notice'])}可使用浏览器的打印功能另存为 PDF。</p>",
        "<h2>贷前分析</h2>", sections,
        "<h2>额度测算</h2>", table(("约束", "金额", "依据"), report["caps"]),
        "<h2>主要指标</h2>", table(("指标", "结果", "依据"), report["metrics"]),
        "<h2>企业关系与事件</h2>",
        table(("关系编号", "起点", "关系", "终点", "生效日期"), report["graph"]),
        table(("事件编号", "主体", "事件", "日期", "关联路径"), report["events"]),
        "<h2>指标计算口径</h2>",
        table(("指标", "公式", "单位", "计算值"), report["indicatorDetails"]),
        "<h2>证据索引</h2>", table(("编号", "来源"), report.get("evidence", ())),
    ]
    for appendix in report.get("appendices", ()):
        parts += [f"<h2>{escape(appendix['title'])}</h2>",
                  table(appendix["headers"], appendix["rows"])]
    parts.append("</body></html>")
    return "".join(parts).encode()
