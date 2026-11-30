FROM public.ecr.aws/docker/library/python:3.12.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY enrich.py .
COPY ref/ ref/

RUN useradd --system --create-home job && chown -R job:job /app
USER job

ENTRYPOINT ["python", "enrich.py"]
