import json
from collections.abc import Iterable
from io import BytesIO

import xlsxwriter

from risk_api.modules.credit_indicators.calculation import (
    INDICATORS,
    calculate,
    source_value,
)
from risk_api.modules.modeling.workbench_model import EnterpriseRecord

MIME_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def build_workbook(
    dataset_id: str,
    records: Iterable[EnterpriseRecord],
    mapping: dict[str, str],
) -> tuple[bytes, dict[str, int]]:
    output = BytesIO()
    counts = dict.fromkeys((item.key for item in INDICATORS), 0)
    # Imported text remains literal even if a company name begins with "=" or looks like a URL.
    options = {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False}
    with xlsxwriter.Workbook(output, options) as workbook:
        summary = workbook.add_worksheet("指标结果")
        details = workbook.add_worksheet("缺失与口径")
        dictionary = workbook.add_worksheet("指标定义")
        header = workbook.add_format(
            {"bold": True, "bg_color": "#15354D", "font_color": "#FFFFFF"}
        )
        percent = workbook.add_format({"num_format": "0.00%"})
        decimal = workbook.add_format({"num_format": "0.00"})
        identity_headers = ("企业编号", "企业名称", "观测记录 ID", "快照", "观测日期", "币种")
        summary.write_row(0, 0, (*identity_headers, *(item.label for item in INDICATORS),
                                 "数据集 ID", "来源记录"), header)
        details.write_row(0, 0, (
            "观测记录 ID", "指标代码", "指标", "原因", "来源记录",
        ), header)
        dictionary.write_row(0, 0, ("指标代码", "指标", "公式", "所需字段", "单位"), header)
        for row, item in enumerate(INDICATORS, 1):
            dictionary.write_row(row, 0, (
                item.key, item.label, item.formula, "、".join(item.inputs), item.unit,
            ))
        offset = len(INDICATORS) + 2
        dictionary.write_row(offset, 0, ("输入字段", "来源列"), header)
        for row, pair in enumerate(sorted(mapping.items()), offset + 1):
            dictionary.write_row(row, 0, pair)

        detail_row = 1
        last_row = 0
        for row, record in enumerate(records, 1):
            last_row = row
            data = record.data
            provenance = json.dumps(data.get("sourceRecord") or {}, ensure_ascii=False)
            company_id = source_value(data, "properties.company_id") or record.node_id
            date = source_value(data, mapping["observation_date"])
            currency = source_value(data, mapping["currency"])
            summary.write_row(row, 0, (
                str(company_id or ""), str(data.get("name") or ""), record.node_id,
                record.snapshot, str(date or ""), str(currency or ""),
            ))
            measurements = calculate(data, mapping)
            for col, item in enumerate(INDICATORS, len(identity_headers)):
                measurement = measurements[item.key]
                if measurement.value is not None:
                    summary.write_number(
                        row, col, float(measurement.value),
                        percent if item.unit == "%" else decimal,
                    )
                    counts[item.key] += 1
                else:
                    details.write_row(detail_row, 0, (
                        record.node_id, item.key, item.label, "；".join(measurement.reasons),
                        provenance,
                    ))
                    detail_row += 1
            summary.write_row(row, len(identity_headers) + len(INDICATORS),
                              (dataset_id, provenance))

        summary.freeze_panes(1, 3)
        summary.set_column(0, 5, 21)
        summary.set_column(6, 6 + len(INDICATORS) - 1, 19)
        summary.set_column(6 + len(INDICATORS), 7 + len(INDICATORS), 42)
        summary.autofilter(0, 0, last_row, 7 + len(INDICATORS))
        details.freeze_panes(1, 1)
        details.set_column(0, 2, 22)
        details.set_column(3, 4, 48)
        dictionary.freeze_panes(1, 1)
        dictionary.set_column(0, 1, 29)
        dictionary.set_column(2, 3, 64)
        dictionary.set_column(4, 4, 12)

    return output.getvalue(), counts
