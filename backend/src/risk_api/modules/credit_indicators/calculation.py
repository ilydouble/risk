from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from math import isfinite

# These names match the UK adapter where its definition is sufficiently specific.
# Broad balance sheet entries such as "debtors" require an explicit source mapping.
DEFAULT_FIELDS = {
    key: f"attributes.{key}"
    for key in (
        "revenue", "revenue_previous", "operating_profit_loss", "assets",
        "current_assets", "current_liabilities", "noncurrent_liabilities", "cash",
    )
}
DEFAULT_FIELDS.update({
    "observation_date": "properties.observation_month",
    "currency": "attributes.financial_currency",
})


@dataclass(frozen=True)
class Indicator:
    key: str
    label: str
    formula: str
    inputs: tuple[str, ...]
    unit: str


RATIOS = (
    Indicator("revenue_growth", "营收同比", "营收 ÷ 上年同期营收 − 1",
              ("revenue", "revenue_previous"), "%"),
    Indicator("operating_margin", "营业利润率", "营业利润 ÷ 营收",
              ("operating_profit_loss", "revenue"), "%"),
    Indicator("debt_to_assets", "资产负债率", "总负债 ÷ 总资产",
              ("total_liabilities", "assets"), "%"),
    Indicator("current_ratio", "流动比率", "流动资产 ÷ 流动负债",
              ("current_assets", "current_liabilities"), "倍"),
    Indicator("cash_ratio", "现金比率", "现金及现金等价物 ÷ 流动负债",
              ("cash", "current_liabilities"), "倍"),
    Indicator("operating_cash_flow_ratio", "经营现金流率", "经营净现金流 ÷ 营收",
              ("operating_cash_flow", "revenue"), "%"),
    Indicator("arrears_rate", "历史逾期率", "逾期期次 ÷ 有完整履约记录的到期期次",
              ("overdue_installments", "covered_installments"), "%"),
    Indicator("neighbor_adverse_rate", "关联不良率", "不良邻居数 ÷ 已覆盖邻居数",
              ("adverse_neighbors", "covered_neighbors"), "%"),
    Indicator("neighbor_coverage", "关联证据覆盖率", "已覆盖邻居数 ÷ 邻居总数",
              ("covered_neighbors", "total_neighbors"), "%"),
)

TURNOVER = (
    Indicator("receivable_days", "应收周转天数", "360 × 平均应收余额 ÷ 销售收入",
              ("average_receivables", "annual_sales"), "天"),
    Indicator("advance_receipt_days", "预收周转天数", "360 × 平均预收余额 ÷ 销售收入",
              ("average_advances_received", "annual_sales"), "天"),
    Indicator("inventory_days", "存货周转天数", "360 × 平均存货余额 ÷ 销售成本",
              ("average_inventory", "cost_of_sales"), "天"),
    Indicator("payable_days", "应付周转天数", "360 × 平均应付余额 ÷ 销售成本",
              ("average_payables", "cost_of_sales"), "天"),
    Indicator("prepayment_days", "预付周转天数", "360 × 平均预付余额 ÷ 销售成本",
              ("average_prepayments", "cost_of_sales"), "天"),
)

DERIVED = (
    Indicator("net_turnover_days", "净周转天数", "存货 + 应收 − 应付 + 预付 − 预收周转天数",
              ("inventory_days", "receivable_days", "payable_days", "prepayment_days",
               "advance_receipt_days"), "天"),
    Indicator("working_capital_need", "营运资金需求",
              "上年销售收入 × (1 − 上年销售利润率) × (1 + 预计营收增速) × 净周转天数 ÷ 360",
              ("annual_sales", "sales_margin", "expected_revenue_growth", "net_turnover_days"),
              "原币"),
    Indicator("funding_gap", "新增资金缺口",
              "max(0, 营运资金需求 − 自有资金 − 现有流贷 − 其他融资)",
              ("working_capital_need", "own_funds", "existing_working_capital_loans",
               "other_committed_finance"), "原币"),
)

INDICATORS = RATIOS + TURNOVER + DERIVED
INPUT_FIELDS = (
    set(DEFAULT_FIELDS) | {key for item in INDICATORS for key in item.inputs}
) - {item.key for item in INDICATORS}


def source_value(data: dict, path: str) -> object:
    section, _, key = path.partition(".")
    if not key:
        return data.get(section)
    values = data.get(section)
    return values.get(key) if isinstance(values, dict) else None


def source_fields(data: dict) -> set[str]:
    fields = {
        key for key, value in data.items()
        if key not in {"split", "label", "sourceRecord"}
        and not isinstance(value, (dict, list)) and value is not None
    }
    for section in ("attributes", "features", "properties"):
        values = data.get(section)
        if isinstance(values, dict):
            fields.update(f"{section}.{key}" for key, value in values.items()
                          if value is not None and not isinstance(value, (dict, list)))
    return fields


def numeric(value: object) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str, Decimal)):
        return None
    literal = str(value).strip()
    if len(literal) > 64:
        return None
    try:
        result = Decimal(literal.removesuffix("%"))
        if literal.endswith("%"):
            result /= 100
        return result if result.is_finite() and abs(result.adjusted()) <= 100 else None
    except InvalidOperation:
        return None


@dataclass(frozen=True)
class Measurement:
    value: Decimal | None
    reasons: tuple[str, ...] = ()


def calculate(data: dict, mapping: dict[str, str]) -> dict[str, Measurement]:
    values = {key: numeric(source_value(data, path)) for key, path in mapping.items()}
    # Only use a subtotal when both components were actually observed.
    if values.get("total_liabilities") is None and "total_liabilities" not in mapping:
        current = values.get("current_liabilities")
        noncurrent = values.get("noncurrent_liabilities")
        if current is not None and noncurrent is not None:
            values["total_liabilities"] = current + noncurrent

    results: dict[str, Measurement] = {}
    for indicator in INDICATORS:
        ids = indicator.inputs
        missing = tuple(key for key in ids if values.get(key) is None)
        if missing:
            upstream = (reason for key in missing
                        for reason in (results[key].reasons if key in results else (key,)))
            results[indicator.key] = Measurement(None, tuple(dict.fromkeys(upstream)))
            continue

        inputs = [values[key] for key in ids]
        numbers = [number for number in inputs if number is not None]
        value = None
        error = "计算口径超出适用范围"
        if indicator in RATIOS or indicator in TURNOVER:
            first, second = numbers
            if second <= 0:
                error = f"{ids[1]} 必须大于零"
            elif indicator in RATIOS[-3:] and (
                first < 0 or first > second or any(n != n.to_integral_value() for n in numbers)
            ):
                error = "分子、分母须为非负整数且分子不大于分母"
            elif indicator in TURNOVER and first < 0:
                error = f"{ids[0]} 不得为负"
            else:
                value = first / second
                if indicator.key == "revenue_growth":
                    value -= 1
                if indicator in TURNOVER:
                    value *= 360
        elif indicator.key == "net_turnover_days":
            inventory, receivables, payables, prepayments, advances = numbers
            value = inventory + receivables - payables + prepayments - advances
        elif indicator.key == "working_capital_need":
            revenue, margin, growth, days = numbers
            if revenue > 0 and margin <= 1 and growth >= -1 and days > 0:
                value = revenue * (1 - margin) * (1 + growth) * days / 360
            else:
                error = "核对营收、利润率、预计增速和正的净周转天数"
        elif indicator.key == "funding_gap":
            need, own_funds, existing, other = numbers
            if min(own_funds, existing, other) >= 0:
                value = max(Decimal(0), need - own_funds - existing - other)

        if value is not None and isfinite(float(value)):
            values[indicator.key] = value
            results[indicator.key] = Measurement(value)
        else:
            results[indicator.key] = Measurement(None, (error,))
    return results
