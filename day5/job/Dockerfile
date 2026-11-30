# Ticket-issue enrichment job (Module 5): validated CSV -> curated Parquet, run once per ECS Fargate task.
# Build: docker build --platform linux/amd64 -t accelya-m5-<id>-enrich:v1 day5/job
# Configuration (BUCKET, LEARNER_ID, CORRELATION_ID, prefixes, LOG_LEVEL) comes from the task definition, not here.

# Python 3.12 slim from ECR Public (Docker Hub rate-limits shared build machines), pinned to an exact patch version.
FROM public.ecr.aws/docker/library/python:3.12.12-slim

# No .pyc files in the image; log lines reach CloudWatch immediately instead of sitting in a buffer.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Dependencies first: this layer is cached and only rebuilt when requirements.txt changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Then only the code and its reference data (a code-only change rebuilds from here down).
COPY enrich.py .
COPY ref/ ref/

# Run as an unprivileged user, never root.
RUN useradd --system --no-create-home --uid 10001 enrich
USER enrich

ENTRYPOINT ["python", "enrich.py"]
