# Enrichment job (Module 5): validated CSV -> curated Parquet, one ECS Fargate run-task per night.
# Build for Fargate x86_64:  docker build --platform linux/amd64 -t accelya-m5-<id>-enrich:v1 day5/job
# Configuration (BUCKET, LEARNER_ID, CORRELATION_ID, ...) comes from the task definition, never from this file.
FROM public.ecr.aws/docker/library/python:3.12.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Dependencies first: this layer is reused while only enrich.py changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY ref/ ref/
COPY enrich.py .

RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin enrich
USER enrich

ENTRYPOINT ["python", "enrich.py"]
