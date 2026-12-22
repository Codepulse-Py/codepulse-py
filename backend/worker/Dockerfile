FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt requirements-worker.txt ./
RUN pip install --no-cache-dir -r requirements-worker.txt

COPY annotation ./annotation
COPY backend ./backend
COPY detectors ./detectors
COPY features ./features
COPY mining ./mining
COPY models ./models
COPY replay ./replay

CMD ["python", "-m", "backend.worker.main"]
