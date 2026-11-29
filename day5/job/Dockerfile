FROM public.ecr.aws/docker/library/python:3.12.9-slim

WORKDIR /app

# Copy and install dependencies first so this layer is cached on code-only changes
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy only the job entrypoint and the reference data it reads at startup
COPY enrich.py .
COPY ref/ ref/

# Run as a non-root user
RUN useradd --no-create-home --shell /bin/false jobuser
USER jobuser

# CORRELATION_ID (and all other config) arrives via the ECS task definition environment block
ENTRYPOINT ["python", "enrich.py"]
