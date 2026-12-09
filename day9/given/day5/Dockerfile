# Ticket-issue enrichment job (Module 5). Build for Fargate (x86_64) from any laptop:
#   docker build --platform linux/amd64 -t accelya-m5-enrich:v1 day5/job
# Base image pinned to an exact version, pulled from ECR Public (no Docker Hub rate limits).
FROM public.ecr.aws/docker/library/python:3.12.12-slim

# Dependencies first: this layer is cached until requirements.txt changes.
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Then the code (changes often, so it comes last).
COPY enrich.py .
COPY ref/ ref/

# Never run as root.
RUN useradd --uid 10001 --no-create-home appuser
USER appuser

# No secrets here: configuration arrives as environment variables from the task definition.
ENV PYTHONUNBUFFERED=1
ENTRYPOINT ["python", "enrich.py"]
