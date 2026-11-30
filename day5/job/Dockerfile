# Accelya M5 - ticket-issue enrichment job (validated CSV -> curated Parquet), run as an ECS Fargate task.
# Build:  docker build --platform linux/amd64 -t accelya-m5-<id>-enrich:v1 day5/job
# Config (BUCKET, LEARNER_ID, CORRELATION_ID, ...) comes from the task definition, never from this file.

FROM public.ecr.aws/docker/library/python:3.12.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Dependencies first: this layer is reused from cache when only enrich.py changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Then only the code and reference data the job needs.
COPY enrich.py .
COPY ref/ ref/

RUN useradd --system --uid 10001 --no-create-home enrich
USER enrich

ENTRYPOINT ["python", "enrich.py"]
