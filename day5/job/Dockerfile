FROM public.ecr.aws/docker/library/python:3.12.8-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN useradd --create-home appuser
COPY enrich.py .
COPY ref/ ref/

USER appuser

ENTRYPOINT ["python", "enrich.py"]
