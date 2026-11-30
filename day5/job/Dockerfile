FROM public.ecr.aws/docker/library/python:3.12.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY enrich.py .
COPY ref/ ref/

RUN useradd --uid 1001 --no-create-home appuser
USER appuser

ENV PYTHONUNBUFFERED=1
ENTRYPOINT ["python", "enrich.py"]