import asyncio
import logging
import re
from base64 import b64encode
from datetime import UTC, datetime
from ipaddress import ip_address, ip_network
from uuid import uuid4

import httpx
from jinja2 import Environment, PackageLoader, StrictUndefined
from pydantic import BaseModel, ConfigDict, field_validator

from risk_api.errors import AppError
from risk_api.modules.chat.service import ChatService
from risk_api.modules.report.facts import Report, timestamp
from risk_api.shared.config import LlmConnectionType, settings

logger = logging.getLogger(__name__)

TEMPLATES = Environment(
    loader=PackageLoader("risk_api.modules.report"), autoescape=True, undefined=StrictUndefined
)
# The gateway waits 30 seconds for headers. Keep time for PDF shaping and transfer.
WRITER_TIMEOUT = 12
LOCAL_NETWORKS = tuple(
    ip_network(net)
    for net in (
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "127.0.0.0/8",
        "fc00::/7",
        "::1/128",
    )
)


class Commentary(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    summary: str
    review: str

    @field_validator("summary", "review")
    @classmethod
    def prose_only(cls, value: str) -> str:
        if not 6 <= len(value) <= 160 or not re.fullmatch(r"[一-鿿，。；、（）“”]+", value):
            raise ValueError("Expected short Chinese prose")
        if re.search(r"授信|额度|评级|等级|概率|违约率|批准|拒贷|建议放贷|万元|百分之", value):
            raise ValueError("Unsupported lending decision or probability")
        return value


def local_endpoint(url: str) -> bool:
    try:
        endpoint = httpx.URL(url)
        address = ip_address(endpoint.host)
        return endpoint.scheme in {"http", "https"} and any(
            address in network for network in LOCAL_NETWORKS
        )
    except (ValueError, httpx.InvalidURL):
        return False


async def commentary(report: Report, chat: ChatService) -> Commentary | None:
    if settings.llm_connection_type != LlmConnectionType.QWEN_SELF_HOSTED or not local_endpoint(
        chat.url
    ):
        return None
    # Only system-defined signals, never names, user-supplied labels or raw statements.
    messages = [
        {
            "role": "system",
            "content": (
                '仅用下列 JSON 写风险报告： {"summary":"综合评述","review":"复核建议"}。'
                "两段各用二十五至八十个汉字，仅使用汉字和中文标点。仅依据列出的信号，"
                "评述说明现象及局限，建议说明需核实的资料。禁止补充事实、数字、信用等级、"
                "额度、概率、因果推断或审批意见。"
            ),
        },
        {"role": "user", "content": report.kind + "。已知信号：" + "；".join(report.signals)},
    ]
    try:
        async with asyncio.timeout(WRITER_TIMEOUT):
            writer = ChatService(chat.http, chat.url, chat.token, chat.model, require_token=False)
            reply = await writer.complete(messages, max_tokens=384)
            return Commentary.model_validate_json(reply.content)
    except (AppError, TimeoutError, ValueError, httpx.HTTPError) as error:
        logger.warning("report.writer_fallback", extra={"error_type": type(error).__name__})
        return None


def render_pdf(report: Report, notes: Commentary | None, serial: str) -> bytes:
    # Keep native PDF dependencies out of startup and OpenAPI generation.
    from weasyprint import HTML
    from weasyprint.urls import URLFetcher

    html = TEMPLATES.get_template("credit.html").render(
        report=report,
        notes=notes,
        serial=serial,
        generated=timestamp(datetime.now(UTC)),
    )
    fetcher = URLFetcher(allowed_protocols=(), allow_redirects=False, fail_on_errors=True)
    return HTML(string=html, url_fetcher=fetcher).write_pdf()


async def generate(report: Report, chat: ChatService) -> tuple[str, str, bool]:
    serial = uuid4().hex[:16].upper()
    notes = await commentary(report, chat)
    document = await asyncio.to_thread(render_pdf, report, notes, serial)
    return f"risk-{serial}.pdf", b64encode(document).decode("ascii"), notes is not None
