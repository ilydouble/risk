"""Fictional source records for the offline credit report demonstration."""

from typing import TypedDict

AS_OF = "2026-06-30"
BORROWER = "DEMO-BORROWER"
COMPANIES = {
    BORROWER: {"name": "示例企业 A · 工业配件", "sector": "工业配件批发", "country": "示例市场甲"},
    "DEMO-PARENT": {"name": "示例企业 B · 控股", "sector": "投资控股", "country": "示例市场甲"},
    "DEMO-AFFILIATE": {
        "name": "示例企业 C · 物流", "sector": "物流服务", "country": "示例市场甲",
    },
    "DEMO-BUYER1": {
        "name": "示例企业 D · 采购", "sector": "设备制造", "country": "示例市场乙",
    },
    "DEMO-BUYER2": {
        "name": "示例企业 E · 采购", "sector": "设备制造", "country": "示例市场乙",
    },
}

# Directed ownership and trading facts, independently dated and cited.
RELATIONSHIPS = (
    ("E1", "DEMO-PARENT", BORROWER, "owns", "持股 75%", "2024-01-01"),
    ("E2", "DEMO-PARENT", "DEMO-AFFILIATE", "owns", "持股 100%", "2024-01-01"),
    ("E3", BORROWER, "DEMO-BUYER1", "sells_to", "客户", "2025-01-01"),
    ("E4", BORROWER, "DEMO-BUYER2", "sells_to", "客户", "2025-01-01"),
)

ADVERSE_EVENTS = (
    ("N1", BORROWER, "一次付款逾期", "2025-11-12"),
    ("N2", "DEMO-AFFILIATE", "被执行记录", "2026-02-10"),
)
# Event coverage is known for the borrower and affiliated company only.
EVENT_COVERAGE = frozenset({BORROWER, "DEMO-AFFILIATE"})

RECEIVABLES = (
    ("T1", "DEMO-BUYER1", 1_500_000),
    ("T2", "DEMO-BUYER2", 900_000),
)

FINANCIAL: dict[str, dict[str, int | str]] = {
    "F1": {
        "revenue": 24_000_000, "revenue_previous": 20_000_000,
        "operating_profit_loss": 1_920_000, "assets": 16_000_000,
        "current_assets": 8_000_000, "current_liabilities": 5_000_000,
        "noncurrent_liabilities": 2_000_000, "cash": 900_000,
        "operating_cash_flow": 2_160_000,
        "annual_sales": 24_000_000, "cost_of_sales": 19_200_000,
        "average_receivables": 2_400_000, "average_advances_received": 0,
        "average_inventory": 3_200_000, "average_payables": 1_600_000,
        "average_prepayments": 0, "sales_margin": "8%",
        "expected_revenue_growth": "5%", "own_funds": 800_000,
        "existing_working_capital_loans": 1_200_000, "other_committed_finance": 0,
    },
    "F2": {"overdue_installments": 1, "covered_installments": 24},
}

class LoanTerms(TypedDict):
    requested: int
    annual_rate: str
    stressed_cash: int
    existing_debt_service: int


LOAN: LoanTerms = {
    "requested": 1_800_000, "annual_rate": "0.05",
    "stressed_cash": 2_400_000, "existing_debt_service": 800_000,
}


class LoanPolicy(TypedDict):
    coverage: str
    single_remaining: int
    group_limit: int
    group_occupied: int


POLICY: LoanPolicy = {
    "coverage": "1.25", "single_remaining": 1_400_000,
    "group_limit": 5_000_000, "group_occupied": 4_100_000,
}


class ExternalRisk(TypedDict):
    market: str
    market_grade: str
    sector: str
    sector_events: int
    sector_observations: int


EXTERNAL: ExternalRisk = {
    "market": "示例市场甲", "market_grade": "演示中等",
    "sector": "工业配件批发", "sector_events": 8, "sector_observations": 200,
}
