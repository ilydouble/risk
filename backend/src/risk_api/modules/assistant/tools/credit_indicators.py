import asyncio
import logging
from collections import Counter
from uuid import UUID, uuid4

from sqlalchemy import Select, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from stellarmesh_objectstorage import StorageError
from strands import tool
from strands.types.tools import AgentTool

from risk_api.errors import AppError
from risk_api.modules.credit_indicators.calculation import (
    DEFAULT_FIELDS,
    INDICATORS,
    INPUT_FIELDS,
    source_fields,
)
from risk_api.modules.credit_indicators.workbook import MIME_TYPE, build_workbook
from risk_api.modules.decision.repository import DecisionRepository
from risk_api.modules.modeling.service import ModelingStorage
from risk_api.modules.modeling.workbench_model import EnterpriseRecord

logger = logging.getLogger(__name__)
MAX_OBSERVATIONS = 5_000
DOWNLOAD_TTL = 1_800


def observations(
    dataset_id: str, company_id: str | None, snapshot: str | None, record_id: str | None,
) -> Select[EnterpriseRecord]:
    record = EnterpriseRecord
    query = select(record).where(record.dataset_id == dataset_id, record.kind == "company")
    if company_id is not None:
        query = query.where(or_(
            record.node_id == company_id,
            record.data.op("->")("properties").op("->>")("company_id") == company_id,
        ))
    if snapshot is not None:
        query = query.where(record.snapshot == snapshot)
    if record_id is not None:
        query = query.where(record.node_id == record_id)
    return query.order_by(record.sequence)


def field_mapping(overrides: dict[str, str] | None) -> dict[str, str]:
    result = DEFAULT_FIELDS.copy()
    for key, path in (overrides or {}).items():
        section, dot, column = path.partition(".")
        if (
            key not in INPUT_FIELDS
            or not path.strip()
            or len(path) > 160
            or (dot and (section not in {"attributes", "features", "properties"} or not column))
            or (not dot and section in {"sourceRecord", "split", "label"})
        ):
            raise ValueError("使用工具目录提供的指标输入与来源列名。")
        result[key] = path
    return result


def success(payload: dict) -> dict:
    return {"status": "success", "content": [{"json": payload}]}


def failure(code: str, message: str) -> dict:
    return {"status": "error", "content": [{"json": {"code": code, "message": message}}]}


def credit_indicator_tools(
    sessions: async_sessionmaker[AsyncSession], owner: str, storage: ModelingStorage,
) -> list[AgentTool]:
    async def load(
        dataset_id: str, company_id: str | None, snapshot: str | None,
        record_id: str | None, limit: int,
    ) -> tuple[str, list[EnterpriseRecord]]:
        identity = str(UUID(dataset_id))
        if any(value is not None and (not value.strip() or len(value) > 512)
               for value in (company_id, snapshot, record_id)):
            raise ValueError("企业、快照及观测标识须使用数据集中可用的非空值。")
        async with sessions() as session:
            await DecisionRepository(session).source(owner, identity)
            query = observations(identity, company_id, snapshot, record_id).limit(limit)
            records = list(await session.scalars(query))
        if not records:
            raise AppError(404, "CREDIT_INDICATOR_NO_ROWS", "未找到符合条件的企业观测记录。")
        return identity, records

    @tool
    async def inspect_credit_indicator_fields(
        dataset_id: str, company_id: str | None = None, snapshot: str | None = None,
    ) -> dict:
        """Inspect observed source fields and indicator requirements in an owned dataset.

        Resolve dataset_id with asset_catalog first. Use the returned qualified field
        paths to map semantically equivalent columns only. This samples up to 25 records
        and returns field names and coverage, not the underlying financial values.
        """
        try:
            identity, records = await load(dataset_id, company_id, snapshot, None, 25)
            counts = Counter(field for row in records for field in source_fields(row.data))
            return success({
                "datasetId": identity,
                "sampleSize": len(records),
                "fields": dict(sorted(counts.items())[:200]),
                "fieldsTruncated": len(counts) > 200,
                "snapshots": sorted({row.snapshot for row in records}),
                "indicatorInputs": sorted(INPUT_FIELDS),
                "indicators": {item.key: {"formula": item.formula, "inputs": item.inputs}
                               for item in INDICATORS},
                "defaults": DEFAULT_FIELDS,
            })
        except ValueError:
            return failure("CREDIT_INDICATOR_ARGUMENT_INVALID",
                           "请使用有效的数据集 UUID 和筛选值。")
        except AppError as error:
            return failure(error.code, error.message)
        except Exception as error:
            logger.warning("credit_indicators.inspect_failed",
                           extra={"cause": type(error).__name__})
            return failure("CREDIT_INDICATOR_FAILED", "指标来源检查失败，请稍后重试。")

    @tool
    async def export_credit_indicators(
        dataset_id: str,
        company_id: str | None = None,
        snapshot: str | None = None,
        record_id: str | None = None,
        mapping: dict[str, str] | None = None,
    ) -> dict:
        """Compute fixed credit indicators from source records and export an Excel workbook.

        Discover the current account's dataset with asset_catalog, then inspect source
        columns with inspect_credit_indicator_fields. mapping maps canonical input names
        to observed field paths, never to numbers or invented fields. Financial periods,
        currency and definitions must be compatible. Turnover metrics require annual sales
        and costs; do not use a monthly value. Event and graph counts must already be
        date-aligned columns with known coverage. Without a filter export all observations
        up to the per-export limit. Use the downloadUrl verbatim in a Markdown link.
        """
        try:
            resolved = field_mapping(mapping)
            identity, records = await load(
                dataset_id, company_id, snapshot, record_id, MAX_OBSERVATIONS + 1
            )
            if len(records) > MAX_OBSERVATIONS:
                return failure(
                    "CREDIT_INDICATOR_TOO_MANY_ROWS",
                    f"请按企业、观测记录或快照缩小范围，每次最多 {MAX_OBSERVATIONS} 条。",
                )
            content, counts = await asyncio.to_thread(build_workbook, identity, records, resolved)
            filename = f"credit-indicators-{uuid4()}.xlsx"
            key = f"credit-indicators/{owner}/{filename}"
            await storage.client.upload_bytes(key, content, content_type=MIME_TYPE)
            ticket = await storage.client.presign_get(key, expires_in=DOWNLOAD_TTL)
            return success({
                "datasetId": identity, "filename": filename, "downloadUrl": ticket.url,
                "expiresInSeconds": DOWNLOAD_TTL, "observationCount": len(records),
                "indicatorsCalculated": counts,
            })
        except ValueError:
            return failure("CREDIT_INDICATOR_ARGUMENT_INVALID", "请核对数据集、筛选值和字段映射。")
        except AppError as error:
            return failure(error.code, error.message)
        except StorageError:
            return failure("CREDIT_INDICATOR_STORAGE_FAILED", "Excel 文件暂时无法保存或签发。")
        except Exception as error:
            logger.warning("credit_indicators.export_failed", extra={"cause": type(error).__name__})
            return failure("CREDIT_INDICATOR_FAILED", "指标计算或 Excel 导出失败，请稍后重试。")

    return [inspect_credit_indicator_fields, export_credit_indicators]
