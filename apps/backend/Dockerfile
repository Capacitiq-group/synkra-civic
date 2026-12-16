# Build from the repository root so the shared-python path dependency is
# inside the build context:
#   docker build -f apps/backend/Dockerfile -t synkra-civic-backend .
FROM python:3.12-slim

WORKDIR /app

COPY apps/backend/pyproject.toml apps/backend/uv.lock apps/backend/README.md ./apps/backend/
COPY apps/backend/src ./apps/backend/src
COPY packages/shared-python ./packages/shared-python

RUN pip install --no-cache-dir --upgrade pip \
 && pip install --no-cache-dir uv \
 && cd apps/backend && uv sync --frozen --no-dev

WORKDIR /app/apps/backend
EXPOSE 8000

CMD ["uv", "run", "--frozen", "--no-dev", "uvicorn", "synkra_civic.main:app", "--host", "0.0.0.0", "--port", "8000"]
