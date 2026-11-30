# Day 5 enrich job: one container task on ECS Fargate (validated CSV -> curated Parquet).
# Build context is day5/job; .dockerignore lets in only enrich.py, requirements.txt and ref/.

# 1. Base image: exact patch version, slim, from ECR Public (Docker Hub rate-limits shared build IPs)
FROM public.ecr.aws/docker/library/python:3.12.12-slim

WORKDIR /app

# 2. Dependencies before code: this layer is cached until requirements.txt changes
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 3. Code last: it changes most, so a code change rebuilds in seconds
COPY enrich.py .
COPY ref/ ref/

# 4. Never run as root
RUN useradd --uid 10001 --no-create-home appuser
USER appuser

# 5. No configuration inside the image: BUCKET, LEARNER_ID, prefixes and CORRELATION_ID
#    arrive as environment variables from the task definition
ENV PYTHONUNBUFFERED=1 
ENTRYPOINT ["python", "enrich.py"]
