# Ticket-issue enrichment job (Module 5): validated CSV -> curated Parquet.
# Runs to completion as one ECS Fargate task. Build from day5/job/:
#   docker build --platform linux/amd64 -t accelya-m5-<learner>-enrich .
# All configuration (BUCKET, LEARNER_ID, CORRELATION_ID, ...) comes from the task definition.

# ECR Public mirror of the official image (Docker Hub throttles shared build IPs); exact patch version.
FROM public.ecr.aws/docker/library/python:3.12.12-slim

# No .pyc files in the image; stdout unbuffered so every JSON log line reaches awslogs immediately.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Dependencies first: this layer is reused on a code-only change.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Unprivileged runtime user (no home dir needed; the job writes only to S3).
RUN useradd --system --no-create-home --uid 10001 enrich

# Only what the job needs: the code and the reference data it loads at import time.
COPY enrich.py .
COPY ref/ ./ref/

USER enrich

ENTRYPOINT ["python", "enrich.py"]
