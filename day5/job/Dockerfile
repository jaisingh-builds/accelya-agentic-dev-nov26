# Ticket-issue enrichment job (Module 5): runs once per ECS Fargate run-task, x86_64.
# Build: docker build --platform linux/amd64 -t $REPO:v1 day5/job
# All configuration (BUCKET, LEARNER_ID, CORRELATION_ID, ...) comes from the ECS task definition.
FROM public.ecr.aws/docker/library/python:3.12.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Dependencies first: this layer stays cached when only enrich.py changes.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Only what the job needs.
COPY ref/ ref/
COPY enrich.py .

RUN useradd --system --uid 10001 --no-create-home enrich
USER enrich

ENTRYPOINT ["python", "enrich.py"]
