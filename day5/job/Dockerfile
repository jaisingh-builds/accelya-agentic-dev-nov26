# Accelya M5 enrichment job: validated CSV -> curated Parquet, run to completion on ECS Fargate (x86_64).
# Build: docker build --platform linux/amd64 -t $REPO:v1 day5/job
FROM public.ecr.aws/docker/library/python:3.12.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Dependencies first: this layer is reused when only enrich.py changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Only what the job needs.
COPY enrich.py .
COPY ref/ ref/

RUN useradd --system --uid 10001 --no-create-home enrich
USER enrich

# Configuration (BUCKET, LEARNER_ID, CORRELATION_ID, ...) comes from the ECS task definition.
ENTRYPOINT ["python", "enrich.py"]
