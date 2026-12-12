FROM ghcr.io/astral-sh/uv:0.8.22-python3.12-bookworm-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-noto-cjk fontconfig \
        libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 \
    && fc-cache -f && rm -rf /var/lib/apt/lists/*
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv UV_HTTP_TIMEOUT=180 UV_CONCURRENT_DOWNLOADS=4 uv sync --frozen --no-dev --no-install-project
COPY backend/src ./src
RUN --mount=type=cache,target=/root/.cache/uv UV_HTTP_TIMEOUT=180 UV_CONCURRENT_DOWNLOADS=4 uv sync --frozen --no-dev --no-editable
RUN --network=none fc-match -f '%{family}' 'Noto Sans CJK SC' | grep -Fq 'Noto Sans CJK SC' \
    && .venv/bin/python -c 'from risk_api.modules.report.service import TEMPLATES; TEMPLATES.get_template("credit.html")' \
    && .venv/bin/python -c 'from weasyprint import HTML; assert HTML(string="<p lang=zh>风险报告</p>").write_pdf().startswith(b"%PDF-")'
COPY backend/alembic.ini ./
COPY backend/alembic ./alembic
COPY backend/seed ./seed
ENV PATH="/app/backend/.venv/bin:${PATH}" PYTHONPATH=/app/backend/src
CMD ["sh", "-c", "alembic upgrade head && python -m risk_api"]
