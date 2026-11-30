FROM public.ecr.aws/docker/library/python:3.12.9-slim

WORKDIR /app

# Copy and install dependencies first so this layer is cached on code-only changes
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy only the job entrypoint and the reference data it reads at startup
COPY enrich.py .
COPY ref/ ref/

# Run as a non-root user
RUN useradd --uid 10001 --no-create-home appuser
USER appuser

# CORRELATION_ID (and all other config) arrives via the ECS task definition environment block
ENV PYTHONUNBUFFERED=1
ENTRYPOINT ["python", "enrich.py"]
