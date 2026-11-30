# Enrichment job (Module 5): validated CSV -> curated Parquet, run once per ECS Fargate task (x86_64).
# Build: docker build --platform linux/amd64 -t $REPO:v1 day5/job
FROM public.ecr.aws/docker/library/python:3.12.7-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Dependencies first: a code-only change reuses this cached layer.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY enrich.py .
COPY ref/ ref/

RUN useradd --create-home --uid 10001 appuser
USER appuser

# BUCKET, LEARNER_ID and CORRELATION_ID come from the task definition / run-task overrides.
ENTRYPOINT ["python", "enrich.py"]
