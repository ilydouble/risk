from typing import Any

from sqlalchemy import Numeric, and_, case, cast, func, literal, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import ColumnElement

from risk_api.errors import AppError
from risk_api.modules.credit_indicators.calculation import DERIVED, RATIOS, TURNOVER
from risk_api.modules.modeling.repository import ModelingRepository
from risk_api.modules.modeling.workbench_model import EnterpriseImport, EnterpriseRecord


async def summarize(session: AsyncSession, owner: str, identity: str) -> dict:
    dataset = await ModelingRepository(session).dataset(owner, identity)
    if await session.get(EnterpriseImport, identity) is None:
        raise AppError(409, "GRAPH_DATA_UNAVAILABLE", "数据集尚未完成企业数据导入。")

    record = EnterpriseRecord
    await session.execute(text("SET LOCAL jit = off"))
    company_key = func.coalesce(record.data["properties"]["company_id"].astext, record.node_id)
    compact = select(
        company_key.label("company_key"), record.data["attributes"].label("attributes"),
        record.data["features"].label("features"),
    ).where(record.dataset_id == identity, record.kind == "company").cte("compact")
    compact = compact.prefix_with("MATERIALIZED")

    def extract_number(key: str):
        values = (compact.c.attributes[key], compact.c.features[key])
        return func.coalesce(*(
            case((func.jsonb_typeof(value) == "number", cast(value.astext, Numeric)))
            for value in values
        )).label(key)

    required = {key for item in RATIOS + TURNOVER for key in item.inputs}
    required.update(("noncurrent_liabilities", "sales_margin", "expected_revenue_growth",
                     "own_funds", "existing_working_capital_loans", "other_committed_finance"))
    source = select(compact.c.company_key, *(extract_number(key) for key in sorted(required))).cte(
        "source_values"
    ).prefix_with("MATERIALIZED")
    expressions: list[ColumnElement[Any]] = [
        func.count(), func.count(func.distinct(source.c.company_key)),
    ]
    values: dict[str, ColumnElement[Any]] = {}
    for indicator in RATIOS + TURNOVER:
        numerator: ColumnElement[Any] = source.c[indicator.inputs[0]]
        denominator = source.c[indicator.inputs[1]]
        if indicator.key == "debt_to_assets":
            numerator = func.coalesce(
                numerator, source.c.current_liabilities + source.c.noncurrent_liabilities,
            )
        valid = denominator > 0
        if indicator in RATIOS[-3:]:
            valid = and_(valid, numerator >= 0, numerator <= denominator,
                         numerator == func.trunc(numerator), denominator == func.trunc(denominator))
        if indicator in TURNOVER:
            valid = and_(valid, numerator >= 0)
        value: ColumnElement[Any] = case((valid, numerator / func.nullif(denominator, 0)))
        if indicator.key == "revenue_growth":
            value = value - 1
        if indicator in TURNOVER:
            value = value * 360
        values[indicator.key] = value

    net_days = (values["inventory_days"] + values["receivable_days"] - values["payable_days"]
                + values["prepayment_days"] - values["advance_receipt_days"])
    sales, margin, growth = source.c.annual_sales, source.c.sales_margin, (
        source.c.expected_revenue_growth
    )
    need = case((
        and_(sales > 0, margin <= 1, growth >= -1, net_days > 0),
        sales * (1 - margin) * (1 + growth) * net_days / 360,
    ))
    own, loans, other = source.c.own_funds, source.c.existing_working_capital_loans, (
        source.c.other_committed_finance
    )
    gap = case((
        and_(need.is_not(None), own >= 0, loans >= 0, other >= 0),
        func.greatest(0, need - own - loans - other),
    ))
    values.update(net_turnover_days=net_days, working_capital_need=need, funding_gap=gap)
    metrics = RATIOS + TURNOVER + DERIVED
    for indicator in metrics:
        value = values[indicator.key]
        # Monetary amounts may use different currencies across observations.
        expressions.extend((func.count(value), func.avg(value) if indicator.unit != "原币"
                            else literal(None, Numeric)))
    result = (await session.execute(select(*expressions).select_from(source))).one()

    kinds = (await session.execute(select(record.kind, func.count()).where(
        record.dataset_id == identity,
    ).group_by(record.kind))).all()
    label = func.coalesce(
        func.nullif(record.data["relation"].astext, ""),
        func.nullif(record.data["type"].astext, ""),
        func.nullif(record.data["kind"].astext, ""),
        record.kind,
    )
    groups = (await session.execute(select(record.kind, label, func.count()).where(
        record.dataset_id == identity, record.kind.in_(("edge", "hyperedge", "event")),
    ).group_by(record.kind, label).order_by(
        func.count().desc(), record.kind, label,
    ).limit(20))).all()
    counts = {kind: count for kind, count in kinds}
    group_count = sum(row[2] for row in groups)
    graph_count = sum(counts.get(kind, 0) for kind in ("edge", "hyperedge", "event"))
    return {
        "datasetId": identity, "datasetName": dataset.name,
        "observationCount": result[0], "companyCount": result[1], "counts": counts,
        "relationshipTypes": [
            {"kind": kind, "label": name, "count": count} for kind, name, count in groups
        ],
        "otherRelationshipCount": graph_count - group_count,
        "indicators": [
            {"id": metric.key, "name": metric.label, "unit": metric.unit,
             "formula": metric.formula, "available": result[2 + pos * 2],
             "mean": float(mean) if (mean := result[3 + pos * 2]) is not None else None}
            for pos, metric in enumerate(metrics)
        ],
    }
