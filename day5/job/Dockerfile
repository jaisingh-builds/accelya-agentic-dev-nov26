# Enrichment job (Module 5): validated CSV -> curated Parquet. Runs to completion on ECS Fargate (x86_64).
# Build: docker build --platform linux/amd64 -t <repo>:v1 day5/job
FROM public.ecr.aws/docker/library/python:3.12.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependencies first: this layer is reused until requirements.txt changes
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Code last: a code-only change rebuilds only these layers
COPY enrich.py .
COPY ref/ ref/

# Run as an unprivileged user
RUN useradd --system --no-create-home --uid 10001 appuser
USER appuser

# Configuration (BUCKET, LEARNER_ID, CORRELATION_ID, ...) comes from the ECS task definition, not from this file
ENTRYPOINT ["python", "enrich.py"]
