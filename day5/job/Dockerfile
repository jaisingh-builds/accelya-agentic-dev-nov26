# Enrichment job (Module 5): validated CSV -> curated Parquet, run once per ECS Fargate task.
# Build: docker build --platform linux/amd64 -t $REPO:v1 day5/job
FROM public.ecr.aws/docker/library/python:3.12.12-slim

WORKDIR /app

# Dependencies first: this layer stays cached when only enrich.py changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Only the job and its reference data (.dockerignore enforces the same).
COPY enrich.py .
COPY ref/ ref/

# Non-root runtime user.
RUN useradd --uid 10001 --no-create-home appuser
USER 10001

# No configuration in the image: BUCKET, LEARNER_ID, prefixes and CORRELATION_ID
# arrive as environment variables from the ECS task definition / run-task overrides.
ENV PYTHONUNBUFFERED=1
ENTRYPOINT ["python", "enrich.py"]
