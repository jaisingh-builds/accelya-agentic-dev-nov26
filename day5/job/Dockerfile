FROM public.ecr.aws/docker/library/python:3.12.12-slim
# pinned, slim, ECR Public
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# cached until requirements change
COPY enrich.py .
COPY ref/ ref/        
# code last: it changes most
RUN useradd --uid 10001 --no-create-home appuser
USER appuser           
# never root
ENTRYPOINT ["python", "enrich.py"]
# config arrives as env vars